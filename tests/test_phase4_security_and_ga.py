"""Phase 4 (v2.0.0 GA) tests: security hardening, bounded HTTP timeouts/retries, network isolation, and GA convergence."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
import tomllib
from pathlib import Path
from unittest.mock import MagicMock, patch

import biomni
import pytest
import requests
import yaml
from biomni.tool._http import DEFAULT_BIO_HTTP_TIMEOUT, get_with_retry, post_with_retry
from biomni.tool.database import _query_rest_api
from fastapi.testclient import TestClient
from services.biomni_runtime.app.main import create_app as create_runtime_app
from services.executor.app.main import create_app as create_executor_app
from services.fusion_api.app.main import create_app as create_fusion_app

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_ga_version_is_2_0_0_across_all_first_party_services():
    assert biomni.__version__ == "2.0.0"

    fusion_app = create_fusion_app()
    runtime_app = create_runtime_app()
    executor_app = create_executor_app()

    assert fusion_app.version == "2.0.0"
    assert runtime_app.version == "2.0.0"
    assert executor_app.version == "2.0.0"

    web_pkg = json.loads((REPO_ROOT / "services/fusion_web/package.json").read_text(encoding="utf-8"))
    assert web_pkg["version"] == "2.0.0"

    client = TestClient(fusion_app)
    caps = client.get("/api/v1/capabilities")
    assert caps.status_code == 200
    assert caps.json()["fusion_api"]["version"] == "2.0.0"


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
    api_deps = " ".join(str(item) for item in dep_groups["api"] if isinstance(item, str)).lower()
    for heavy_llm_pkg in ("langchain", "langgraph", "openai", "anthropic"):
        assert heavy_llm_pkg not in api_deps, (
            f"pyproject.toml [dependency-groups.api] should stay decoupled from {heavy_llm_pkg}"
        )

    assert {"include-group": "api"} in dep_groups["runtime"]
    runtime_deps = " ".join(str(item) for item in dep_groups["runtime"] if isinstance(item, str)).lower()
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
assert app.version == "2.0.0", app.version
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


def test_biomni_llm_never_sources_bash_profile_or_spawns_shell():
    llm_source = (REPO_ROOT / "biomni/llm.py").read_text(encoding="utf-8")
    assert "bash_profile" not in llm_source
    assert "subprocess" not in llm_source


def test_all_biomni_tool_http_calls_have_explicit_bounded_timeouts():
    tool_dir = REPO_ROOT / "biomni/tool"
    offenders: list[str] = []
    for py_file in sorted(tool_dir.glob("*.py")):
        if py_file.name == "_http.py":
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if (
                isinstance(func, ast.Attribute)
                and isinstance(func.value, ast.Name)
                and func.value.id == "requests"
                and func.attr in {"get", "post", "put", "delete", "request"}
            ):
                has_timeout = any(kw.arg == "timeout" for kw in node.keywords)
                if not has_timeout:
                    offenders.append(f"{py_file.name}:{node.lineno} requests.{func.attr}() missing timeout")
    assert offenders == [], f"Unbounded requests calls found: {offenders}"


def test_http_retry_helper_recovers_from_transient_503_and_connection_errors():
    transient_resp = MagicMock(spec=requests.Response)
    transient_resp.status_code = 503
    ok_resp = MagicMock(spec=requests.Response)
    ok_resp.status_code = 200

    with (
        patch("biomni.tool._http.time.sleep") as sleep_mock,
        patch(
            "biomni.tool._http.requests.get",
            side_effect=[requests.ConnectionError("reset"), transient_resp, ok_resp],
        ) as get_mock,
    ):
        resp = get_with_retry("https://api.example.org/v1/gene")
        assert resp is ok_resp
        assert get_mock.call_count == 3
        for call in get_mock.call_args_list:
            assert call.kwargs["timeout"] == DEFAULT_BIO_HTTP_TIMEOUT
        assert sleep_mock.call_count == 2
        transient_resp.close.assert_called_once()


def test_http_retry_helper_raises_after_exhausting_bounded_retries():
    with (
        patch("biomni.tool._http.time.sleep"),
        patch("biomni.tool._http.requests.post", side_effect=requests.Timeout("read timed out")) as post_mock,
    ):
        with pytest.raises(requests.Timeout):
            post_with_retry("https://api.example.org/v1/search", max_retries=1)
        assert post_mock.call_count == 2


def test_database_query_rest_api_uses_bounded_default_timeout_and_retries():
    transient_resp = MagicMock(spec=requests.Response)
    transient_resp.status_code = 502
    transient_resp.text = "Bad Gateway"
    transient_resp.raise_for_status.side_effect = requests.HTTPError("502 Server Error", response=transient_resp)
    ok_resp = MagicMock(spec=requests.Response)
    ok_resp.status_code = 200
    ok_resp.text = '{"gene":"EGFR"}'
    ok_resp.headers = {"content-type": "application/json"}
    ok_resp.json.return_value = {"gene": "EGFR"}
    ok_resp.url = "https://api.example.org/gene/EGFR"
    ok_resp.raise_for_status.return_value = None

    with (
        patch("biomni.tool.database.time.sleep"),
        patch("biomni.tool.database.requests.get", side_effect=[transient_resp, ok_resp]) as get_mock,
    ):
        result = _query_rest_api("https://api.example.org/gene/EGFR")
        assert result["success"] is True
        assert result["result"] == {"gene": "EGFR"}
        assert get_mock.call_count == 2
        assert get_mock.call_args_list[0].kwargs["timeout"] == DEFAULT_BIO_HTTP_TIMEOUT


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

    with patch("services.biomni_runtime.app.main.urllib_request.build_opener", return_value=fake_opener):
        ok_metrics = client.get("/executor-proxy/metrics")
        assert ok_metrics.status_code == 200
        assert ok_metrics.json()["cpu_count"] == 16

        ok_pkgs = client.get("/executor-proxy/envs/proj-alpha_1/packages")
        assert ok_pkgs.status_code == 200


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
            with patch("services.biomni_runtime.app.main.urllib_request.build_opener", return_value=fake_opener):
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
    with patch("services.biomni_runtime.app.main.urllib_request.build_opener", return_value=err_opener):
        stream_err = client.post(
            "/executor-proxy/envs/proj-1/packages/stream",
            json={"ecosystem": "python", "packages": ["scipy"]},
            headers={"Accept": "text/event-stream"},
        )
        assert stream_err.status_code == 409
        assert "Overlay busy" in stream_err.text
