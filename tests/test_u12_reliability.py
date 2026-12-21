"""Tests for U-12 reliability hardening, streaming install logs, and trace dedup."""

from __future__ import annotations

import io
import json
import sys
import time
from urllib.error import HTTPError

from biomni.agent.events import AgentEvent, enter_plan_mode
from biomni.agent.executor_client import ExecutionStreamEvent, ExecutorClient
from fastapi.testclient import TestClient
from services.biomni_runtime.app import main as runtime_main
from services.executor.app import main as executor
from services.executor.app.env_manager import ProjectEnvManager
from services.fusion_api.app.main import create_app as create_fusion_app
from services.fusion_api.app.main_models import RunRecord


def _executor_app(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir(exist_ok=True)
    (root / "task").mkdir(exist_ok=True)
    envs_root = tmp_path / "envs"
    envs_root.mkdir(exist_ok=True)
    monkeypatch.setattr(executor, "_durable_execution_identity", lambda _state, _workspace: None)
    return executor.create_app(
        workspace_root=str(root),
        state_root=str(tmp_path / "private"),
        envs_root=str(envs_root),
    )


def test_executor_cancel_fence_tombstones_only_unadmitted_run(tmp_path, monkeypatch):
    app = _executor_app(tmp_path, monkeypatch)
    with TestClient(app) as client:
        # Unfenced unknown run preserves existing contract.
        unfenced = client.post("/runs/unknown-run/cancel")
        assert unfenced.status_code == 200
        assert unfenced.json()["accepted"] is False
        assert unfenced.json()["terminated"] is False

        # Fenced unknown run writes durable fence tombstone and blocks future admission.
        fenced = client.post("/runs/zombied-run/cancel?fence=true")
        assert fenced.status_code == 200
        assert fenced.json()["accepted"] is True
        assert fenced.json()["terminated"] is True
        assert fenced.json()["cancelled"] is True
        assert "fence" in app.state.executor_proofs.targets("zombied-run")

        blocked = client.post(
            "/execute",
            json={"language": "python", "code": "print(1)", "workspace_path": "task", "run_id": "zombied-run"},
        )
        assert blocked.status_code == 409

        # Existing unconfirmed local admission must NOT be forged by fence=true.
        app.state.executor_proofs.admit("active-crash", "local")
        crash_ack = client.post("/runs/active-crash/cancel?fence=true").json()
        assert crash_ack["accepted"] is True
        assert crash_ack["terminated"] is False
        assert "fence" not in app.state.executor_proofs.targets("active-crash")


def test_runtime_cancel_forwards_fence_on_missing_session(monkeypatch):
    captured: list[tuple[str, bool]] = []

    class FakeExecutorClient:
        def __init__(self, _base_url: str) -> None:
            pass

        def cancel_run(self, run_id: str, *, fence: bool = False) -> dict[str, bool]:
            captured.append((run_id, fence))
            return {"accepted": True, "terminated": True, "namespace_reset": False}

    monkeypatch.setenv("BIOMNI_EXECUTOR_URL", "http://fake-executor:8010")
    monkeypatch.setattr(runtime_main, "ExecutorClient", FakeExecutorClient)
    client = TestClient(runtime_main.create_app())

    resp = client.post("/sessions/gone-sess/runs/gone-run/cancel?fence=true")
    assert resp.status_code == 200
    assert resp.json()["terminated"] is True
    assert captured == [("gone-run", True)]


def test_fusion_api_restart_settle_uses_fence_and_unlocks_session(tmp_path):
    class RestartFenceRuntime:
        def __init__(self) -> None:
            self.calls: list[tuple[str, str, bool]] = []

        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id or "s-restart", "workspace_path": workspace_path}

        def cancel_run(self, session_id: str, run_id: str, *, fence: bool = False) -> dict[str, bool]:
            self.calls.append((session_id, run_id, fence))
            return {"accepted": fence, "terminated": fence, "namespace_reset": False}

    runtime = RestartFenceRuntime()
    db_path = tmp_path / "fusion.sqlite3"
    app1 = create_fusion_app(storage_path=str(db_path), runtime_client_factory=lambda: runtime)
    with TestClient(app1) as client1:
        assert client1.post("/api/v1/sessions", json={"session_id": "s-restart"}).status_code == 200
        app1.state.storage.create_run(RunRecord(id="r-stuck", session_id="s-restart", status="awaiting_approval"))

    # Restart against the same SQLite DB: startup requests api_restart cancel and settles with fence=True.
    app2 = create_fusion_app(storage_path=str(db_path), runtime_client_factory=lambda: runtime)
    with TestClient(app2) as client2:
        runs = client2.get("/api/v1/sessions/s-restart/runs").json()["runs"]
        assert runs[0]["status"] == "cancelled"
        assert ("s-restart", "r-stuck", True) in runtime.calls


def test_hitl_approval_race_unlocks_orphaned_run_with_409():
    class DeadGateRuntime:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id or "s-race", "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, files=None):
            yield enter_plan_mode(
                summary="Approve missing package.",
                steps=[],
                approval_id="appr-race",
                approval_kind="package_install",
                package_request={"ecosystem": "python", "packages": ["tabulate"]},
                session_id=session_id,
            )
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

        def decide_plan_approval(self, session_id, run_id, approval_id, action, *, feedback=None):
            return {"accepted": False, "resumed": False}

    app = create_fusion_app(runtime_client_factory=lambda: DeadGateRuntime())
    with TestClient(app) as client:
        assert client.post("/api/v1/sessions", json={"session_id": "s-race"}).status_code == 200
        stream_resp = client.post("/api/v1/sessions/s-race/messages", json={"message": "use tabulate"})
        assert stream_resp.status_code == 200
        run_id = client.get("/api/v1/sessions/s-race/runs").json()["runs"][0]["id"]
        # Simulate run currently suspended at awaiting_approval when runtime lost gate state.
        app.state.storage.update_run_status("s-race", run_id, status="awaiting_approval")

        resp = client.post(
            f"/api/v1/sessions/s-race/runs/{run_id}/plan-approval",
            json={"approval_id": "appr-race", "action": "approve"},
        )
        assert resp.status_code == 409
        assert client.get("/api/v1/sessions/s-race/plan-approval").json()["approval"]["status"] == "expired"
        assert client.get("/api/v1/sessions/s-race/runs").json()["runs"][0]["status"] == "cancelled"


def test_runtime_sse_emits_keepalive_comments_during_wait(monkeypatch):
    monkeypatch.setenv("BIOMNI_RUNTIME_SSE_KEEPALIVE_SECONDS", "0.05")

    class SlowAdapter:
        def bind_run(self, _run_id: str) -> None:
            pass

        def stream_message(self, _message: str, **_kwargs):
            yield AgentEvent(type="trace", content="waiting", metadata={"phase": "plan_approval_requested"})
            time.sleep(0.18)
            yield AgentEvent(type="done", metadata={"ok": True})

    app = runtime_main.create_app(adapter_factory=lambda **_kw: SlowAdapter())
    with TestClient(app) as client:
        assert client.post("/sessions", json={"session_id": "s-keep"}).status_code == 200
        resp = client.post("/sessions/s-keep/messages/stream", json={"message": "hi"})
        assert resp.status_code == 200
        assert ": keepalive\n\n" in resp.text
        assert "event: done" in resp.text


def test_env_manager_streams_stdout_and_strips_r_pkg_markers(tmp_path, monkeypatch):
    manager = ProjectEnvManager(tmp_path / "envs", identity=None)

    def fake_run_python(command, *, env, cwd, timeout_seconds, on_chunk=None):
        if on_chunk is not None:
            on_chunk("stdout", "Preparing venv...\n")
            on_chunk("stderr", "Resolved 1 package\n")
        return "Preparing venv...\n", "Resolved 1 package\n", 0, False

    monkeypatch.setattr(manager, "_run_subprocess", fake_run_python)
    monkeypatch.setattr("shutil.which", lambda name: sys.executable if name in {"uv", "Rscript"} else None)
    events = list(manager.install_packages_stream("proj-s", ecosystem="python", packages=["humanize"]))
    assert events[0]["type"] == "install_started"
    assert any(e["type"] == "install_stdout" and "Preparing venv" in e["content"] for e in events)
    assert any(e["type"] == "install_stderr" and "Resolved 1 package" in e["content"] for e in events)
    assert events[-1]["type"] == "install_completed"
    assert events[-1]["metadata"]["ok"] is True

    # R internal __BIOMNI_PKG__ marker lines must be stripped from live stdout chunks.
    def fake_run_r(command, *, env, cwd, timeout_seconds, on_chunk=None):
        if on_chunk is not None:
            on_chunk("stdout", "trying URL 'https://packagemanager.posit.co/pkg.tar.gz'\n")
            on_chunk("stdout", "__BIOMNI_PKG__\tpheatmap\t1.0.13\n")
        return "trying URL\n__BIOMNI_PKG__\tpheatmap\t1.0.13\n", "", 0, False

    monkeypatch.setattr(manager, "_run_subprocess", fake_run_r)
    r_events = list(manager.install_packages_stream("proj-s", ecosystem="r", packages=["pheatmap"]))
    stdout_chunks = [e["content"] for e in r_events if e["type"] == "install_stdout"]
    assert any("trying URL" in chunk for chunk in stdout_chunks)
    assert all("__BIOMNI_PKG__" not in chunk for chunk in stdout_chunks)
    assert r_events[-1]["metadata"]["installed"] == [{"name": "pheatmap", "version": "1.0.13", "requested": True}]


def test_fusion_api_streaming_package_install_proxy_and_csrf_preflight():
    class FakeExecClient:
        base_url = "http://secret-internal-exec:8010"

        def __init__(self, fail_status: int | None = None) -> None:
            self.fail_status = fail_status

        def stream_install_project_packages(self, env_id, *, ecosystem, packages, source=None, timeout_seconds=300):
            if self.fail_status is not None:
                body = io.BytesIO(json.dumps({"detail": f"quota hit at {self.base_url}"}).encode("utf-8"))
                raise HTTPError(f"{self.base_url}/envs/{env_id}/packages/stream", self.fail_status, "err", None, body)
            yield ExecutionStreamEvent(type="install_started", metadata={"env_id": env_id, "packages": packages})
            yield ExecutionStreamEvent(type="install_stdout", content="Installing...\n")
            yield ExecutionStreamEvent(
                type="install_completed",
                metadata={"env_id": env_id, "ecosystem": ecosystem, "ok": True, "exit_code": 0, "timed_out": False},
            )

    app = create_fusion_app(executor_client_factory=lambda: FakeExecClient())
    with TestClient(app) as client:
        project_id = client.post("/api/v1/projects", json={"title": "Stream Test"}).json()["id"]
        resp = client.post(
            f"/api/v1/projects/{project_id}/packages/stream",
            json={"ecosystem": "python", "packages": ["humanize"]},
        )
        assert resp.status_code == 200
        assert "event: install_started" in resp.text
        assert "event: install_stdout" in resp.text
        assert "event: install_completed" in resp.text

    quota_app = create_fusion_app(executor_client_factory=lambda: FakeExecClient(fail_status=507))
    with TestClient(quota_app) as client:
        project_id = client.post("/api/v1/projects", json={"title": "Quota Test"}).json()["id"]
        resp = client.post(
            f"/api/v1/projects/{project_id}/packages/stream",
            json={"ecosystem": "python", "packages": ["humanize"]},
        )
        assert resp.status_code == 507
        assert "secret-internal-exec" not in resp.text


def test_executor_client_cancel_run_fence_query_param():
    seen: list[str] = []

    def transport(method: str, url: str, *, json=None):
        seen.append(url)
        return {"run_id": "r1", "accepted": True, "terminated": True, "namespace_reset": False}

    client = ExecutorClient("http://exec:8010", transport=transport)
    client.cancel_run("r1")
    client.cancel_run("r1", fence=True)
    assert seen == [
        "http://exec:8010/runs/r1/cancel",
        "http://exec:8010/runs/r1/cancel?fence=true",
    ]


def test_a1_package_install_skips_duplicate_plan_resumed_trace():
    from types import SimpleNamespace

    from biomni.agent.a1 import A1

    agent = object.__new__(A1)
    agent._last_approval_outcome = SimpleNamespace(
        approval_id="appr-1",
        action="approve",
        feedback=None,
    )
    agent._last_approval_meta = {"approval_kind": "package_install"}
    agent._pending_package_install = {
        "approval_id": "appr-1",
        "emitted": False,
        "package_request": {"ecosystem": "python", "packages": ["tabulate"], "env_id": "proj-1"},
    }
    agent.env_id = "proj-1"
    events, consumed = agent._consume_approval_stream_events({"next_step": "install_packages", "messages": []})
    assert consumed is True
    phases = [e["metadata"]["phase"] for e in events]
    assert phases == ["package_install_started"]
