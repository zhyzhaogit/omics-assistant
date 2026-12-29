from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import time
import types
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from services import tooluniverse_mcp as probe
from services.agent_runtime.app.native_agent.prompts import build_system_prompt
from services.agent_runtime.app.native_agent.skills import RunSkillView
from services.executor.app.main import create_app
from services.executor.app.tooluniverse import query_uniprot_function

FAKE_SERVER = Path(__file__).parent / "fixtures" / "tooluniverse_stdio_server.py"
HAS_MCP = importlib.util.find_spec("mcp") is not None
needs_mcp = pytest.mark.skipif(not HAS_MCP, reason="optional MCP SDK is not installed in the main environment")


def query(mode="success", **kwargs):
    return asyncio.run(
        probe.query_protein_function(
            command=(sys.executable, str(FAKE_SERVER), mode),
            accession="P05067",
            run_id="probe-run-1",
            **kwargs,
        )
    )


def test_disabled_probe_does_not_import_sdk_or_spawn(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("disabled probe must not start a provider")

    monkeypatch.setattr(probe, "_call_mcp", unexpected)
    result = asyncio.run(probe.query_protein_function(accession="P05067", run_id="disabled"))
    assert result["status"] == "disabled"
    assert result["run_id"] == "disabled"
    assert "mcp" not in sys.modules or HAS_MCP


@pytest.mark.parametrize(
    "accession",
    [
        "",
        "p05067",
        "P05067-1",
        "../../uploads/counts.csv",
        "https://example.com",
        "P05067\npatient data",
        "P05067 ",
        {"file": "counts.csv"},
        None,
    ],
)
def test_private_or_freeform_input_is_rejected_before_provider_start(accession, monkeypatch):
    async def unexpected(*args, **kwargs):
        pytest.fail("invalid input reached provider")

    monkeypatch.setattr(probe, "_call_mcp", unexpected)
    with pytest.raises(ValueError, match="accession"):
        asyncio.run(
            probe.query_protein_function(
                command=("/unused",),
                accession=accession,
                run_id="input-check",
            )
        )


@pytest.mark.parametrize("accession", ["P05067", "Q9Y261", "A0A024RBG1"])
def test_accession_validation_allows_canonical_public_identifiers(accession, monkeypatch):
    async def fake(command, arguments, *, timeout_seconds):
        assert arguments == {"accession": accession}
        return {"server_reported": {"name": "fake", "version": "test"}}, {
            "content": [{"type": "text", "text": "function"}],
        }

    monkeypatch.setattr(probe, "_call_mcp", fake)
    result = asyncio.run(probe.query_protein_function(command=("/unused",), accession=accession, run_id="valid"))
    assert result["status"] == "protocol_ok"
    assert result["provider_target"] == "tooluniverse"
    assert result["result_semantics_verified"] is False
    assert "provider" not in result and "source" not in result


@pytest.mark.parametrize("timeout", [0, -1, 301, float("nan"), float("inf"), True])
def test_timeout_is_bounded(timeout):
    with pytest.raises(ValueError, match="timeout"):
        query(timeout_seconds=timeout)


@pytest.mark.parametrize("run_id", ["", "../secret", "private\ntext", "x" * 129, None])
def test_run_identity_is_validated(run_id):
    with pytest.raises(ValueError, match="run_id"):
        asyncio.run(probe.query_protein_function(command=("/unused",), accession="P05067", run_id=run_id))


def test_missing_optional_sdk_is_explicit(monkeypatch):
    monkeypatch.setitem(sys.modules, "mcp", None)
    result = query()
    assert result["status"] == "unavailable"
    assert result["error_code"] == "mcp_sdk_missing"
    assert "response" not in result


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (ModuleNotFoundError("private dependency detail", name="httpx"), "provider_dependency_missing"),
        (ImportError("private import detail"), "provider_dependency_incompatible"),
    ],
)
def test_dependency_errors_are_not_misreported_as_missing_mcp(error, code, monkeypatch):
    async def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(probe, "_call_mcp", fail)
    result = query()
    assert result["status"] == "unavailable"
    assert result["error_code"] == code
    assert "private" not in json.dumps(result)


@pytest.mark.parametrize("command", ["echo unsafe shell string", ("",), ("x\0y",), (123,), (), ("relative",)])
def test_command_must_be_an_explicit_nonempty_argument_vector(command):
    with pytest.raises(ValueError, match="command"):
        asyncio.run(probe.query_protein_function(command=command, accession="P05067", run_id="command-test"))


@needs_mcp
def test_real_stdio_protocol_preserves_all_content_and_hashes(monkeypatch):
    monkeypatch.setenv("BIOMNI_CUSTOM_API_KEY", "private-sentinel")
    monkeypatch.setenv("UNRELATED_SECRET", "private-sentinel")
    monkeypatch.setenv("OPENAI_API_KEY", "private-sentinel")
    monkeypatch.setenv("HTTP_PROXY", "private-sentinel")
    result = query()
    assert result["status"] == "protocol_ok"
    assert result["tool"] == "UniProt_get_function_by_accession"
    assert result["server_reported"] == {"name": "fake-tooluniverse", "version": "test-not-a-release"}
    assert result["protocol_version"]
    assert result["target_provider_release"] == "1.5.7"
    assert result["provider_version_verified"] is False
    contents = [item["text"] for item in result["response"]["content"]]
    assert contents == ["Protein function for P05067", "Public source only"]
    assert result["arguments"] == {"accession": "P05067"}
    assert result["arguments_sha256"] == hashlib.sha256(b'{"accession":"P05067"}').hexdigest()
    encoded = json.dumps(result["response"], sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    assert result["response_sha256"] == hashlib.sha256(encoded).hexdigest()
    assert result["record_url_hint"] == "https://www.uniprot.org/uniprotkb/P05067/entry"
    assert "private-sentinel" not in json.dumps(result)


@needs_mcp
def test_discovery_can_find_the_tool_on_a_later_page():
    assert query("paginated")["status"] == "protocol_ok"


@needs_mcp
def test_structured_json_is_preserved_without_asserting_scientific_truth():
    result = query("structured_success")
    assert result["status"] == "protocol_ok"
    assert result["response"]["structuredContent"] == {"result": ["function"]}
    assert result["result_semantics_verified"] is False


@needs_mcp
@pytest.mark.parametrize(
    ("mode", "status"),
    [
        ("mcp_error", "tool_error"),
        ("semantic_error", "tool_error"),
        ("structured_error", "tool_error"),
        ("missing_tool", "unavailable"),
        ("oversized", "response_too_large"),
        ("disconnect", "unavailable"),
        ("empty", "tool_error"),
        ("blank_text", "tool_error"),
        ("resource", "unsupported_content"),
    ],
)
def test_protocol_failures_never_become_success(mode, status):
    result = query(mode)
    assert result["status"] == status
    if mode in {"oversized", "resource"}:
        assert "response" not in result
    if mode == "oversized":
        assert result["response_bytes"] > 65536
        assert result["response_sha256"]
        assert "response" not in result


@needs_mcp
@pytest.mark.parametrize("mode", ["hang_initialize", "hang_list", "hang_call"])
def test_protocol_timeout_is_explicit(mode):
    result = query(mode, timeout_seconds=0.3)
    assert result["status"] == "timeout"
    assert "response" not in result


def _is_running(pid):
    # Reparented zombies cannot execute, but may await the container init's reap.
    path = Path(f"/proc/{pid}/stat")
    return path.exists() and path.read_text().split(") ", 1)[1].split()[0] != "Z"


@needs_mcp
@pytest.mark.parametrize("cancel", [False, True])
def test_timeout_and_cancel_leave_no_provider_or_descendant(tmp_path, cancel):
    marker = tmp_path / "probe-pids"
    pids = []

    async def exercise():
        task = asyncio.create_task(
            probe.query_protein_function(
                command=(sys.executable, str(FAKE_SERVER), "hang_descendant", str(marker)),
                accession="P05067",
                run_id="cleanup-check",
                timeout_seconds=10 if cancel else 0.5,
            )
        )
        try:
            for _ in range(200):
                if marker.exists() and len(marker.read_text().splitlines()) == 2:
                    break
                await asyncio.sleep(0.01)
            pids.extend(int(pid) for pid in marker.read_text().splitlines())
            assert len(pids) == 2
            if cancel:
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await asyncio.wait_for(task, timeout=5)
            else:
                assert (await asyncio.wait_for(task, timeout=5))["status"] == "timeout"
            assert not any(_is_running(pid) for pid in pids), "MCP provider or child survived"
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            for pid in pids:
                if _is_running(pid):
                    os.kill(pid, 9)

    asyncio.run(exercise())


@needs_mcp
def test_provider_task_can_be_cancelled():
    async def exercise():
        task = asyncio.create_task(
            probe.query_protein_function(
                command=(sys.executable, str(FAKE_SERVER), "hang_call"),
                accession="P05067",
                run_id="cancel-probe",
                timeout_seconds=10,
            )
        )
        await asyncio.sleep(0.3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, timeout=4)

    asyncio.run(exercise())


def test_runtime_dynamic_mcp_module_is_not_available_in_executor(tmp_path, monkeypatch):
    workspace = tmp_path / "session"
    workspace.mkdir()
    module_name = "mcp_servers.runtime_only_probe"
    runtime_module = types.ModuleType(module_name)
    runtime_module.query = lambda: "runtime-only"
    monkeypatch.setitem(sys.modules, module_name, runtime_module)
    assert sys.modules[module_name].query() == "runtime-only"
    with TestClient(create_app(workspace_root=str(tmp_path))) as executor:
        response = executor.post(
            "/execute",
            json={
                "language": "python",
                "workspace_path": str(workspace),
                "run_id": "boundary-test",
                "code": f"import importlib; importlib.import_module({module_name!r})",
            },
        )
    assert response.status_code == 200
    assert response.json()["exit_code"] != 0
    assert "ModuleNotFoundError" in response.json()["stderr"]


def _executor_provider_call_code() -> str:
    return (
        "import json\n"
        "from services.executor.app.tooluniverse import query_uniprot_function\n"
        "print(json.dumps(query_uniprot_function('P05067'), sort_keys=True))\n"
    )


@pytest.mark.parametrize(
    "enabled, command",
    [(None, ""), (None, "secret"), ("false", "secret"), ("false", '["/mock", "secret"]'), ("true", "   ")],
)
def test_executor_worker_disabled(tmp_path, monkeypatch, enabled, command):
    monkeypatch.delenv("BIOMNI_TOOLUNIVERSE_ENABLED", raising=False)
    if enabled:
        monkeypatch.setenv("BIOMNI_TOOLUNIVERSE_ENABLED", enabled)
    monkeypatch.setenv("BIOMNI_TOOLUNIVERSE_COMMAND", command)
    monkeypatch.delenv("BIOMNI_TOOLUNIVERSE_TIMEOUT_SECONDS", raising=False)
    workspace = tmp_path / "session"
    workspace.mkdir()
    with TestClient(create_app(workspace_root=str(tmp_path))) as executor:
        response = executor.post(
            "/execute",
            json={
                "language": "python",
                "workspace_path": str(workspace),
                "session_key": "tooluniverse-disabled",
                "run_id": "tooluniverse-disabled-run",
                "code": _executor_provider_call_code(),
            },
        )
    assert response.status_code == 200
    body = response.json()
    assert "secret" not in response.text
    assert body["exit_code"] == 0, body
    result = json.loads(body["stdout"])
    assert result["status"] == "disabled"
    assert result["run_id"] == "tooluniverse-disabled-run"
    assert not (workspace / "results").exists()


@pytest.mark.parametrize(
    "enabled, command, available",
    [
        ("false", '["/mock", "secret"]', False),
        ("true", "", False),
        ("true", "   ", False),
        ("true", "[]", False),
        ("true", "invalid-secret", False),
        ("true", '["/mock", "secret"]', True),
    ],
)
def test_prompt_only_advertises_configured_helper(monkeypatch, enabled, command, available):
    monkeypatch.setenv("BIOMNI_TOOLUNIVERSE_ENABLED", enabled)
    monkeypatch.setenv("BIOMNI_TOOLUNIVERSE_COMMAND", command)
    prompt = build_system_prompt(skill_view=RunSkillView({}, ""))
    assert ("query_uniprot_function" in prompt) is available
    assert "secret" not in prompt
    assert "/mock" not in prompt


def test_prompt_filters_selected_skills_against_run_view():
    view = RunSkillView({"custom:active": {}, "builtin": {}}, "")
    prompt = build_system_prompt(
        skill_view=view,
        task_context={"selected_skill_ids": ["custom:missing", " builtin ", "custom:active", "builtin", "disabled"]},
    )
    assert "User-selected skills for this run: builtin, custom:active\n" in prompt
    assert "custom:missing" not in prompt
    assert "disabled" not in prompt


def test_executor_helper_does_not_accept_provider_command_override(monkeypatch):
    with pytest.raises(TypeError, match="unexpected keyword argument"):
        query_uniprot_function("P05067", command=("/tmp/provider",))  # type: ignore[call-arg]
    monkeypatch.setenv("BIOMNI_RUN_ID", "current-run")
    with pytest.raises(ValueError, match="current Executor run"):
        query_uniprot_function("P05067", run_id="other-run")


@needs_mcp
def test_executor_worker_passes_run_id_to_real_fake_provider(tmp_path, monkeypatch):
    monkeypatch.setenv("BIOMNI_TOOLUNIVERSE_ENABLED", "true")
    monkeypatch.setenv(
        "BIOMNI_TOOLUNIVERSE_COMMAND",
        json.dumps([sys.executable, str(FAKE_SERVER), "success"]),
    )
    monkeypatch.setenv("BIOMNI_TOOLUNIVERSE_TIMEOUT_SECONDS", "20")
    workspace = tmp_path / "session"
    workspace.mkdir()
    with TestClient(create_app(workspace_root=str(tmp_path))) as executor:
        response = executor.post(
            "/execute",
            json={
                "language": "python",
                "workspace_path": str(workspace),
                "session_key": "tooluniverse-enabled",
                "run_id": "tooluniverse-enabled-run",
                "code": _executor_provider_call_code(),
            },
        )
    assert response.status_code == 200
    body = response.json()
    assert body["exit_code"] == 0, body
    result = json.loads(body["stdout"])
    assert result["status"] == "protocol_ok"
    assert result["run_id"] == "tooluniverse-enabled-run"
    assert result["response"]["content"][0]["text"] == "Protein function for P05067"
    evidence_path = workspace / "results" / "tooluniverse" / "tooluniverse-enabled-run" / "P05067.json"
    assert result["evidence_artifact_path"] == "results/tooluniverse/tooluniverse-enabled-run/P05067.json"
    evidence = json.loads(evidence_path.read_text())
    assert evidence["status"] == "protocol_ok"
    assert evidence["run_id"] == "tooluniverse-enabled-run"
    assert evidence["response_sha256"] == result["response_sha256"]
    assert "response" not in evidence


@needs_mcp
def test_executor_one_shot_python_passes_run_id_to_provider(tmp_path, monkeypatch):
    monkeypatch.setenv("BIOMNI_TOOLUNIVERSE_ENABLED", "true")
    monkeypatch.setenv(
        "BIOMNI_TOOLUNIVERSE_COMMAND",
        json.dumps([sys.executable, str(FAKE_SERVER), "success"]),
    )
    workspace = tmp_path / "one-shot"
    workspace.mkdir()
    with TestClient(create_app(workspace_root=str(tmp_path))) as executor:
        response = executor.post(
            "/execute",
            json={
                "language": "python",
                "workspace_path": str(workspace),
                "run_id": "tooluniverse-one-shot-run",
                "code": _executor_provider_call_code(),
            },
        )
    assert response.status_code == 200
    body = response.json()
    assert body["exit_code"] == 0, body
    result = json.loads(body["stdout"])
    assert result["status"] == "protocol_ok"
    assert result["run_id"] == "tooluniverse-one-shot-run"


@needs_mcp
def test_executor_cancel_terminates_tooluniverse_provider_group(tmp_path, monkeypatch):
    monkeypatch.setenv("BIOMNI_TOOLUNIVERSE_ENABLED", "true")
    marker = tmp_path / "provider-pids"
    monkeypatch.setenv(
        "BIOMNI_TOOLUNIVERSE_COMMAND",
        json.dumps([sys.executable, str(FAKE_SERVER), "hang_descendant", str(marker)]),
    )
    workspace = tmp_path / "cancel"
    workspace.mkdir()
    app = create_app(workspace_root=str(tmp_path))
    with TestClient(app) as executor, ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(
            executor.post,
            "/execute",
            json={
                "language": "python",
                "workspace_path": str(workspace),
                "run_id": "tooluniverse-cancel-run",
                "code": _executor_provider_call_code(),
                "timeout_seconds": 30,
            },
        )
        # The cold worker imports the provider before it can publish both PIDs.
        deadline = time.monotonic() + 10
        lines = []
        while time.monotonic() < deadline and not future.done():
            lines = marker.read_text().splitlines() if marker.exists() else []
            if len(lines) == 2:
                break
            time.sleep(0.02)
        cancellation = executor.post("/runs/tooluniverse-cancel-run/cancel")
        assert len(lines) == 2, "provider and descendant must both start before cancellation"
        pids = [int(pid) for pid in lines]
        assert cancellation.status_code == 200
        assert cancellation.json()["terminated"] is True
        response = future.result(timeout=10)
    assert response.status_code == 200
    assert response.json()["cancelled"] is True
    survivors = []
    for pid in pids:
        if _is_running(pid):
            try:
                survivors.append((pid, Path(f"/proc/{pid}/stat").read_text()))
            except OSError:
                survivors.append((pid, "unreadable"))
    assert not survivors, survivors


def test_cli_is_disabled_without_an_explicit_command():
    result = subprocess.run(
        [sys.executable, "-m", "scripts.tooluniverse_mcp_probe", "--accession", "P05067", "--run-id", "cli-test"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(result.stdout)["status"] == "disabled"


def test_cli_does_not_silently_disable_an_explicit_empty_command():
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "scripts.tooluniverse_mcp_probe",
            "--accession",
            "P05067",
            "--run-id",
            "cli-test",
            "--server-command",
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2
    assert json.loads(result.stdout)["status"] == "invalid_input"
