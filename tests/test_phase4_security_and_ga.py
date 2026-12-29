"""Phase 4 / v3.3.0 GA tests: security hardening, bounded HTTP timeouts/retries, network isolation, and GA convergence."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
import tomllib
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import requests
import yaml
from fastapi.testclient import TestClient

import omics_assistant
from omics_assistant.data_access import cbioportal
from services.agent_runtime.app.main import create_app as create_runtime_app
from services.executor.app.main import create_app as create_executor_app
from services.fusion_api.app.main import create_app as create_fusion_app

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_ga_version_across_all_first_party_services():
    assert omics_assistant.__version__ == "3.3.0"

    fusion_app = create_fusion_app()
    runtime_app = create_runtime_app()
    executor_app = create_executor_app()

    assert fusion_app.version == "3.3.0"
    assert runtime_app.version == "3.3.0"
    assert executor_app.version == "3.3.0"

    web_pkg = json.loads((REPO_ROOT / "services/fusion_web/package.json").read_text(encoding="utf-8"))
    assert web_pkg["version"] == "3.3.0"

    client = TestClient(fusion_app)
    caps = client.get("/api/v1/capabilities")
    assert caps.status_code == 200
    assert caps.json()["fusion_api"]["version"] == "3.3.0"


def test_compose_network_segmentation_readonly_datalake_and_resource_limits():
    for rel_path in ("docker-compose.yml", "deploy/compose.dev.yml"):
        raw = yaml.safe_load((REPO_ROOT / rel_path).read_text(encoding="utf-8"))
        networks = raw.get("networks", {})
        assert "app-net" in networks, f"{rel_path} missing app-net"
        assert "executor-net" in networks, f"{rel_path} missing executor-net"

        services = raw["services"]
        for svc_name in ("fusion-api", "biomni-runtime", "executor", "executor-r-base"):
            svc = services[svc_name]
            assert "cpus" in svc, f"{rel_path}:{svc_name} missing cpus limit"
            assert "mem_limit" in svc, f"{rel_path}:{svc_name} missing mem_limit"
            assert "pids_limit" in svc, f"{rel_path}:{svc_name} missing pids_limit"

        # Lateral isolation: fusion-api is on app-net ONLY; executors are on executor-net ONLY;
        # biomni-runtime bridges app-net <-> executor-net.
        assert services["fusion-api"]["networks"] == ["app-net"]
        assert services["executor"]["networks"] == ["executor-net"]
        assert services["executor-r-base"]["networks"] == ["executor-net"]
        assert set(services["biomni-runtime"]["networks"]) == {"app-net", "executor-net"}

        # fusion-api reaches executor exclusively via biomni-runtime's allowlisted bridge.
        assert (
            services["fusion-api"]["environment"]["BIOMNI_EXECUTOR_URL"] == "http://biomni-runtime:8001/executor-proxy"
        )
        assert services["biomni-runtime"]["environment"]["BIOMNI_WORKSPACE_ROOT"] == "/app/workspace"

    # Production standalone docker-compose.yml mounts omics-data strictly read-only.
    prod_raw = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    for svc_name in ("executor", "executor-r-base", "biomni-runtime"):
        vols = prod_raw["services"][svc_name]["volumes"]
        assert "omics-data:/app/data:ro" in vols
        assert "omics-data:/app/data" not in vols


def test_standalone_dockerfiles_use_non_root_uid_1000_and_lean_api_requirements():
    for dockerfile_name in ("Dockerfile.fusion-api", "Dockerfile.runtime"):
        content = (REPO_ROOT / "docker/standalone" / dockerfile_name).read_text(encoding="utf-8")
        assert "USER 1000:1000" in content, f"{dockerfile_name} must drop privileges to USER 1000:1000"

    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    dep_groups = pyproject["dependency-groups"]
    assert dep_groups["api"] == ["omics-assistant"]
    api_deps = " ".join(pyproject["project"]["dependencies"]).lower()
    for heavy_llm_pkg in ("langchain", "langgraph", "openai", "anthropic"):
        assert heavy_llm_pkg not in api_deps, (
            f"pyproject.toml [project.dependencies] should stay decoupled from {heavy_llm_pkg}"
        )

    assert dep_groups["runtime"] == ["omics-assistant[runtime]"]
    assert dep_groups["executor"] == ["omics-assistant[executor]"]
    runtime_deps = " ".join(pyproject["project"]["optional-dependencies"]["runtime"]).lower()
    assert "mcp>=" in runtime_deps
    assert "langchain-aws" in runtime_deps

    executor_r_deps = " ".join(str(item) for item in dep_groups["executor-r"] if isinstance(item, str)).lower()
    for core_pkg in ("fastapi", "uvicorn", "pydantic"):
        assert core_pkg in executor_r_deps

    assert list((REPO_ROOT / "docker/standalone").glob("requirements-*.txt")) == []

    expected_groups = {
        "Dockerfile.fusion-api": "api",
        "Dockerfile.runtime": "runtime",
        "Dockerfile.executor": "executor",
        "Dockerfile.executor-r-base": "executor-r",
        "Dockerfile.executor-r-omics": "executor-r",
    }
    for dockerfile_name, group_name in expected_groups.items():
        content = (REPO_ROOT / "docker/standalone" / dockerfile_name).read_text(encoding="utf-8")
        assert "COPY pyproject.toml uv.lock ./" in content, f"{dockerfile_name} must copy pyproject.toml and uv.lock"
        assert '"uv>=0.6.15"' in content, f"{dockerfile_name} must install uv>=0.6.15 for uv.lock revision 3"
        assert f"--frozen --no-dev --no-emit-project --only-group {group_name}" in content, (
            f"{dockerfile_name} must export dependency group {group_name} from uv.lock"
        )


def test_lean_fusion_api_creates_app_without_any_llm_or_heavy_bio_imports():
    script = """
import os, sys
os.environ["BIOMNI_FUSION_DB_PATH"] = ""
os.environ["BIOMNI_ALLOW_MEMORY_STORAGE"] = "1"
os.environ["BIOMNI_AUTH_MODE"] = "disabled"
BLOCKED = (
    "langchain",
    "langchain_core",
    "langgraph",
    "openai",
    "anthropic",
    "scipy",
    "rdkit",
    "Bio",
    "scanpy",
    "lifelines",
    "statsmodels",
)
class BlockHeavyImports:
    def find_spec(self, fullname, path, target=None):
        if fullname == "Bio" or any(fullname == p or fullname.startswith(p + ".") for p in BLOCKED):
            raise ModuleNotFoundError(f"Blocked heavy dependency in lean fusion-api: {fullname}")
        return None
sys.meta_path.insert(0, BlockHeavyImports())
from services.fusion_api.app.main import create_app
app = create_app()
assert app.version == "3.3.0", app.version
assert len(app.openapi()["paths"]) >= 80, len(app.openapi()["paths"])
"""
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Lean fusion-api import failed:\n{proc.stderr}"


def test_model_factory_never_sources_bash_profile_or_spawns_shell():
    llm_source = (REPO_ROOT / "omics_assistant/llm.py").read_text(encoding="utf-8")
    assert "bash_profile" not in llm_source
    assert "subprocess" not in llm_source


def test_data_access_http_calls_have_bounded_timeouts_and_disable_redirects():
    tree = ast.parse(Path(cbioportal.__file__).read_text(encoding="utf-8"))
    methods = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if not isinstance(node.func.value, ast.Name) or node.func.value.id != "requests":
            continue
        methods.add(node.func.attr)
        options = {kw.arg: kw.value for kw in node.keywords}
        assert ast.literal_eval(options["timeout"]) == (10, 60)
        assert ast.literal_eval(options["allow_redirects"]) is False
    assert methods == {"get", "post"}


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
def test_cbioportal_recovers_from_connection_error_and_transient_http_status(status):
    transient = MagicMock(spec=requests.Response, status_code=status)
    transient.raise_for_status.side_effect = requests.HTTPError(response=transient)
    ok = MagicMock(spec=requests.Response, status_code=200)
    ok.json.return_value = {"hugoGeneSymbol": "EGFR"}
    with (
        patch.object(cbioportal.time, "sleep") as sleep,
        patch.object(requests, "get", side_effect=[requests.ConnectionError("reset"), transient, ok]) as get,
    ):
        result = cbioportal.query_cbioportal("/genes/EGFR")
    assert result == {"success": True, "result": {"hugoGeneSymbol": "EGFR"}}
    assert get.call_count == 3
    assert all(call.kwargs["timeout"] == (10, 60) for call in get.call_args_list)
    assert sleep.call_count == 2
    transient.close.assert_called_once()
    ok.close.assert_called_once()


@pytest.mark.parametrize(("retries", "attempts"), [(-1, 1), (1, 2), (20, 3)])
def test_cbioportal_stops_after_bounded_post_timeouts(retries, attempts):
    with (
        patch.object(cbioportal.time, "sleep") as sleep,
        patch.object(requests, "post", side_effect=requests.Timeout("read timed out")) as post,
    ):
        result = cbioportal.query_cbioportal(
            "/studies/study/clinical-data/fetch", method="POST", json_data={"ids": ["P1"]}, max_retries=retries
        )
    assert result == {"success": False, "error": "read timed out"}
    assert post.call_count == attempts
    assert sleep.call_count == attempts - 1


@pytest.mark.parametrize("status", [302, 400, 403, 404, 200])
def test_cbioportal_does_not_retry_redirects_client_errors_or_invalid_json(status):
    response = MagicMock(spec=requests.Response, status_code=status)
    if status >= 400:
        response.raise_for_status.side_effect = requests.HTTPError("client error", response=response)
    response.json.side_effect = ValueError("invalid JSON")
    with patch.object(requests, "get", return_value=response) as get, patch.object(cbioportal.time, "sleep") as sleep:
        result = cbioportal.query_cbioportal("/studies")
    assert result["success"] is False
    get.assert_called_once()
    assert get.call_args.kwargs["allow_redirects"] is False
    sleep.assert_not_called()
    response.close.assert_called_once()
    if status != 200:
        response.json.assert_not_called()


def test_runtime_executor_proxy_enforces_strict_path_allowlist(monkeypatch):
    monkeypatch.setenv("BIOMNI_EXECUTOR_URL", "http://executor:8010")
    app = create_runtime_app()
    client = TestClient(app)

    for disallowed in (
        "/executor-proxy/admin",
        "/executor-proxy/healthcheck_evil",
        "/executor-proxy/metrics_internal",
        "/executor-proxy/envs/../secret",
        "/executor-proxy/envs/proj-1/other",
        "/executor-proxy/runs/run-1/other",
    ):
        resp = client.get(disallowed)
        assert resp.status_code == 403, f"Expected 403 for {disallowed}, got {resp.status_code}"

    fake_upstream = MagicMock()
    fake_upstream.__enter__.return_value = fake_upstream
    fake_upstream.__exit__.return_value = False
    fake_upstream.read.return_value = b'{"status":"ok","cpu_count":16}'
    fake_upstream.status = 200
    fake_upstream.headers = {"Content-Type": "application/json"}

    fake_opener = MagicMock()
    fake_opener.open.return_value = fake_upstream

    with patch("services.agent_runtime.app.main.urllib_request.build_opener", return_value=fake_opener):
        ok_metrics = client.get("/executor-proxy/metrics")
        assert ok_metrics.status_code == 200
        assert ok_metrics.json()["cpu_count"] == 16

        ok_pkgs = client.get("/executor-proxy/envs/proj-alpha_1/packages")
        assert ok_pkgs.status_code == 200


@pytest.mark.anyio
async def test_executor_proxy_forwards_each_small_chunk_before_completion(monkeypatch):
    from http.client import HTTPResponse
    from io import BytesIO

    from starlette.requests import Request

    monkeypatch.setenv("BIOMNI_EXECUTOR_URL", "http://executor:8010")
    app = create_runtime_app()
    route = next(route for route in app.routes if getattr(route, "path", "") == "/executor-proxy/{subpath:path}")
    frames = [b"event: install_started\ndata: {}\n\n", b"event: install_completed\ndata: {}\n\n"]
    body = b"".join(b"%x\r\n" % len(frame) + frame + b"\r\n" for frame in frames)
    sock = MagicMock()
    sock.makefile.return_value = BytesIO(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n" + body + b"0\r\n\r\n")
    upstream = HTTPResponse(sock)
    upstream.begin()

    async def receive():
        return {"type": "http.request", "body": b"{}"}

    path = "envs/project/packages/stream"
    request = Request({"type": "http", "method": "POST", "path": f"/executor-proxy/{path}", "headers": []}, receive)
    with patch("services.agent_runtime.app.main.urllib_request.build_opener") as opener:
        opener.return_value.open.return_value = upstream
        response = await route.endpoint(path, request)
        chunks = [chunk async for chunk in response.body_iterator]
    assert chunks == frames
    assert upstream.closed


def test_runtime_executor_proxy_runs_off_event_loop_and_forwards_stream_http_errors(monkeypatch):
    import asyncio
    import io
    import time
    from urllib import error as urllib_error

    import httpx

    monkeypatch.setenv("BIOMNI_EXECUTOR_URL", "http://executor:8010")
    app = create_runtime_app()

    class SlowResponse:
        status = 200
        headers = {"Content-Type": "application/json"}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            time.sleep(0.45)
            return b'{"ok":true}'

    async def _exercise_concurrency():
        fake_opener = MagicMock()
        fake_opener.open.return_value = SlowResponse()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://runtime") as aclient:
            with patch("services.agent_runtime.app.main.urllib_request.build_opener", return_value=fake_opener):
                t0 = time.perf_counter()
                proxy_task = asyncio.create_task(aclient.post("/executor-proxy/execute", json={"code": "1+1"}))
                await asyncio.sleep(0.02)
                health_resp = await aclient.get("/health")
                health_elapsed = time.perf_counter() - t0
                proxy_resp = await proxy_task
                assert health_resp.status_code == 200
                assert proxy_resp.status_code == 200
                assert health_elapsed < 0.25, f"Event loop blocked for {health_elapsed:.3f}s during /executor-proxy"

    asyncio.run(_exercise_concurrency())

    err_opener = MagicMock()
    err_opener.open.side_effect = urllib_error.HTTPError(
        url="http://executor:8010/envs/proj-1/packages/stream",
        code=409,
        msg="Conflict",
        hdrs={"Content-Type": "application/json"},  # type: ignore[arg-type]
        fp=io.BytesIO(b'{"detail":"Overlay busy"}'),
    )
    client = TestClient(app)
    with patch("services.agent_runtime.app.main.urllib_request.build_opener", return_value=err_opener):
        stream_err = client.post(
            "/executor-proxy/envs/proj-1/packages/stream",
            json={"ecosystem": "python", "packages": ["scipy"]},
            headers={"Accept": "text/event-stream"},
        )
        assert stream_err.status_code == 409
        assert "Overlay busy" in stream_err.text
