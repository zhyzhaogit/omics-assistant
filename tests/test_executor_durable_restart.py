"""Restart-surviving exact-run proof integration; no credentials or live model."""

import asyncio
import json
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from services.executor.app import main as executor


def _app(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir(exist_ok=True)
    (root / "task").mkdir(exist_ok=True)
    # Host gate tests orchestration only; real credentials are tested in containers.
    monkeypatch.setattr(executor, "_durable_execution_identity", lambda _state, _workspace: None)
    return executor.create_app(workspace_root=str(root), state_root=str(tmp_path / "private"))


def _request(**kwargs):
    return {"language": "python", "code": "print(3)", "workspace_path": "task", "run_id": "exact", **kwargs}


def test_native_cancel_after_first_dispatch_rejection_fences_late_execution(tmp_path, monkeypatch):
    from omics_assistant.agent.executor_client import ExecutorClient
    from services.agent_runtime.app.native_agent import NativeAgentAdapter

    monkeypatch.setenv("BIOMNI_EXECUTOR_MIN_FREE_DISK_BYTES", str(10**18))
    with TestClient(_app(tmp_path, monkeypatch)) as client:

        def transport(method, url, *, json):
            return client.request(method, url, json=json).raise_for_status().json()

        adapter = NativeAgentAdapter(
            session_id="session", executor_client=ExecutorClient("http://testserver", transport=transport)
        )
        adapter.bind_run("exact")
        assert client.post("/execute/stream", json=_request()).status_code == 503
        assert adapter.cancel_run("exact")["terminated"] is True
    monkeypatch.delenv("BIOMNI_EXECUTOR_MIN_FREE_DISK_BYTES")
    with TestClient(_app(tmp_path, monkeypatch)) as client:
        assert client.post("/execute/stream", json=_request()).status_code == 409
        assert client.post("/execute", json=_request(run_id="other")).status_code == 200


def _start(client, workspace, **kwargs):
    marker = workspace / "started"
    result = {}

    def execute():
        result["response"] = client.post(
            "/execute",
            json=_request(
                code="from pathlib import Path\nimport time\nPath('started').touch()\ntime.sleep(20)",
                **kwargs,
            ),
        )

    thread = threading.Thread(target=execute)
    thread.start()
    deadline = time.monotonic() + 4
    while not marker.exists() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert marker.exists()
    return thread, result


@pytest.mark.parametrize("session_key", [None, "persistent"])
def test_stop_proof_survives_restart_and_denies_cross_mode_replay(tmp_path, monkeypatch, session_key):
    app = _app(tmp_path, monkeypatch)
    with TestClient(app) as client:
        thread, _ = _start(client, tmp_path / "workspace/task", session_key=session_key)
        try:
            first = client.post("/runs/exact/cancel").json()
            assert first["terminated"] is True
        finally:
            client.post("/runs/exact/cancel")
            thread.join(5)
        assert not thread.is_alive()
    with TestClient(_app(tmp_path, monkeypatch)) as client:
        assert client.post("/runs/exact/cancel").json() == first
        for route in ("/execute", "/execute/stream"):
            assert client.post(route, json=_request(session_key="replacement")).status_code == 409
        assert client.post("/runs/unknown/cancel").json()["accepted"] is False
        assert client.post("/execute", json=_request(run_id="fresh")).json()["stdout"] == "3\n"


@pytest.mark.parametrize("session_key", [None, "idle"])
def test_clean_shutdown_records_physical_targets_only_after_cleanup(tmp_path, monkeypatch, session_key):
    with TestClient(_app(tmp_path, monkeypatch)) as client:
        assert client.post("/execute", json=_request(session_key=session_key)).status_code == 200
    with TestClient(_app(tmp_path, monkeypatch)) as client:
        ack = client.post("/runs/exact/cancel").json()
        assert ack["terminated"] is True
        assert ack["namespace_reset"] is bool(session_key)


def test_crash_pending_owner_is_not_inferred_stopped_or_replayed(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    # A committed admission survives owner death; no lifecycle-confirmed shutdown.
    app.state.executor_proofs.admit("old", "local")
    app.state.executor_proofs.close()
    with TestClient(_app(tmp_path, monkeypatch)) as client:
        ack = client.post("/runs/old/cancel").json()
        assert ack["accepted"] is True
        assert ack["terminated"] is False
        assert client.post("/execute", json=_request(run_id="old")).status_code == 409


def test_failed_lifespan_does_not_create_generation_receipt(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    app.state.executor_proofs.admit("not-stopped", "local")
    monkeypatch.setattr(
        app.state.executor_local, "shutdown", lambda: (_ for _ in ()).throw(RuntimeError("unconfirmed"))
    )

    async def exercise():
        async with app.router.lifespan_context(app):
            pass

    with pytest.raises(RuntimeError, match="unconfirmed"):
        asyncio.run(exercise())
    with TestClient(_app(tmp_path, monkeypatch)) as client:
        assert client.post("/runs/not-stopped/cancel").json()["terminated"] is False


def test_remote_success_cannot_hide_unconfirmed_local_or_other_remote(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    proofs = app.state.executor_proofs
    proofs.admit("mixed", "local")
    proofs.admit("mixed", "remote:http://original")
    proofs.admit("mixed", "remote:http://second")
    called = []

    def cancel(url, _run):
        called.append(url)
        return {"accepted": True, "terminated": url == "http://original", "namespace_reset": False}

    monkeypatch.setattr(executor, "_forward_cancel", cancel)
    with TestClient(app) as client:
        ack = client.post("/runs/mixed/cancel").json()
        assert ack["terminated"] is False
        assert sorted(called) == ["http://original", "http://second"]
    with TestClient(_app(tmp_path, monkeypatch)) as client:
        assert client.post("/runs/mixed/cancel").json()["terminated"] is False


def test_partial_worker_reset_does_not_claim_all_targets_stopped(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    proofs = app.state.executor_proofs
    proofs.admit("partial", "session:stopped")
    proofs.admit("partial", "remote:http://runner")
    proofs.confirm("partial", "session:stopped", namespace_reset=True)
    monkeypatch.setattr(
        executor,
        "_forward_cancel",
        lambda *a: {"accepted": True, "terminated": False, "namespace_reset": True},
    )
    with TestClient(app) as client:
        ack = client.post("/runs/partial/cancel").json()
        assert ack["accepted"] is True
        assert ack["terminated"] is False
        assert ack["namespace_reset"] is True
        assert proofs.targets("partial")["remote:http://runner"]["terminated"] is False
    assert executor._cancel_ack({"accepted": True, "terminated": False, "namespace_reset": True}) == {
        "accepted": True,
        "terminated": False,
        "namespace_reset": True,
    }


def test_router_shutdown_does_not_prove_remote_work_or_forget_old_url(tmp_path, monkeypatch):
    profile = SimpleNamespace(id="r-base", language="r", runner_url="http://old", available=True)
    monkeypatch.setattr(executor, "_execution_profiles", lambda: [profile])
    monkeypatch.setattr(
        executor,
        "_forward_execute",
        lambda *a: (
            a[4]()
            or executor.ExecuteResponse(
                language="r",
                profile_id="r-base",
                stdout="ok",
                stderr="",
                exit_code=0,
            )
        ),
    )
    with TestClient(_app(tmp_path, monkeypatch)) as client:
        assert client.post("/execute", json=_request(language="r", code="cat(1)")).status_code == 200
    profile.runner_url = "http://new"
    called = []
    monkeypatch.setattr(
        executor,
        "_forward_cancel",
        lambda url, run: called.append(url) or {"accepted": False, "terminated": False, "namespace_reset": False},
    )
    with TestClient(_app(tmp_path, monkeypatch)) as client:
        assert client.post("/runs/exact/cancel").json()["terminated"] is False
        assert called == ["http://old"]


def test_same_run_accumulates_worker_generations_and_local_steps(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    with TestClient(app) as client:
        for key in (None, "first", "second", None, "first"):
            assert client.post("/execute", json=_request(session_key=key)).status_code == 200
        targets = app.state.executor_proofs.targets("exact")
        assert "local" in targets
        assert len([name for name in targets if name.startswith("session:")]) == 2
        assert client.post("/runs/exact/cancel").json()["terminated"] is True


def test_durable_mode_refuses_non_root_and_workspace_overlap(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir()
    monkeypatch.setattr(executor.os, "geteuid", lambda: 1000)
    with pytest.raises(ValueError, match="root"):
        executor.create_app(workspace_root=str(root), state_root=str(tmp_path / "private"))


def test_state_cannot_overlap_workspace_or_use_symlink_ancestry(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir()
    monkeypatch.setattr(executor.os, "geteuid", lambda: 0)
    with pytest.raises(ValueError, match="outside"):
        executor._durable_execution_identity(root / "private", root)
    private = tmp_path / "private"
    private.mkdir()
    link = tmp_path / "linked-private"
    link.symlink_to(private)
    with pytest.raises(ValueError, match="symlinks"):
        executor._durable_execution_identity(link, root)
    with pytest.raises(ValueError, match="ancestry"):
        executor._durable_execution_identity(private, root)


def test_receipt_commit_failure_never_returns_stop_success_and_retry_is_exact(tmp_path, monkeypatch):
    import sqlite3

    app = _app(tmp_path, monkeypatch)
    proofs = app.state.executor_proofs
    with TestClient(app, raise_server_exceptions=False) as client:
        assert client.post("/execute", json=_request()).status_code == 200
        original = proofs.confirm_quiescent

        def fail(_run_id):
            raise sqlite3.OperationalError("interrupted commit")

        monkeypatch.setattr(proofs, "confirm_quiescent", fail)
        assert client.post("/runs/exact/cancel").status_code == 500
        assert proofs.targets("exact")["local"]["terminated"] is False
        monkeypatch.setattr(proofs, "confirm_quiescent", original)
        assert client.post("/runs/exact/cancel").json()["terminated"] is True


def test_recreated_session_key_cannot_prove_a_different_old_worker(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    registry = app.state.executor_sessions
    with TestClient(app) as client:
        assert client.post("/execute", json=_request(session_key="recycled")).status_code == 200
        first_token = registry.sessions["recycled"].worker_token
        assert registry.sessions["recycled"].terminate("worker_terminated")
        assert client.post("/execute", json=_request(session_key="recycled")).status_code == 200
        second_token = registry.sessions["recycled"].worker_token
        assert first_token != second_token
        targets = app.state.executor_proofs.targets("exact")
        assert targets["session:" + first_token]["quiescent"] is True
        assert targets["session:" + second_token]["quiescent"] is False
        assert client.post("/runs/exact/cancel").json()["terminated"] is True
        assert registry.sessions["recycled"].process is None


def test_stopping_old_run_does_not_interrupt_a_new_run_using_shared_worker(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    with TestClient(app) as client:
        assert client.post("/execute", json=_request(run_id="old", session_key="shared")).status_code == 200
        thread, _ = _start(client, tmp_path / "workspace/task", run_id="new", session_key="shared")
        try:
            assert client.post("/runs/old/cancel").json()["terminated"] is False
            assert thread.is_alive()
            assert client.post("/runs/new/cancel").json()["terminated"] is True
            assert client.post("/runs/old/cancel").json()["terminated"] is True
        finally:
            client.post("/runs/new/cancel")
            thread.join(5)
        assert not thread.is_alive()


def test_shutdown_attempts_every_local_group_after_first_proof_write_failure(tmp_path, monkeypatch):
    import sqlite3

    app = _app(tmp_path, monkeypatch)
    proofs = app.state.executor_proofs
    local = app.state.executor_local
    first, second = object(), object()
    local.processes.update({first: "first", second: "second"})
    proofs.admit("first", "local")
    proofs.admit("second", "local")
    attempted = []
    monkeypatch.setattr(executor, "_terminate_process", lambda p: attempted.append(p) or True)
    finish = proofs.finish_local

    def fail_first(run):
        if run == "first":
            raise sqlite3.OperationalError("proof disk failure")
        return finish(run)

    monkeypatch.setattr(proofs, "finish_local", fail_first)

    async def exercise():
        async with app.router.lifespan_context(app):
            pass

    with pytest.raises(ExceptionGroup, match="proof failed"):
        asyncio.run(exercise())
    assert attempted == [first, second]
    with TestClient(_app(tmp_path, monkeypatch)) as client:
        assert client.post("/runs/first/cancel").json()["terminated"] is False


def test_session_shutdown_attempts_other_worker_after_first_proof_failure(tmp_path, monkeypatch):
    import sqlite3

    app = _app(tmp_path, monkeypatch)
    registry = app.state.executor_sessions
    with TestClient(app) as client:
        for key in ("one", "two"):
            assert client.post("/execute", json=_request(run_id=key, session_key=key)).status_code == 200
        workers = [registry.sessions[key].process for key in ("one", "two")]
        quiesce = app.state.executor_proofs.quiesce_target
        attempts = []

        def fail_first(target):
            attempts.append(target)
            if len(attempts) == 1:
                raise sqlite3.OperationalError("proof disk failure")
            return quiesce(target)

        monkeypatch.setattr(app.state.executor_proofs, "quiesce_target", fail_first)
        try:
            with pytest.raises(ExceptionGroup, match="proof failed"):
                registry.shutdown()
            assert len(attempts) == 2
            assert all(not worker.is_alive() for worker in workers)
        finally:
            monkeypatch.setattr(app.state.executor_proofs, "quiesce_target", quiesce)


def test_mixed_cancel_attempts_all_targets_despite_first_proof_failure(tmp_path, monkeypatch):
    import sqlite3

    app = _app(tmp_path, monkeypatch)
    proofs = app.state.executor_proofs
    for target in ("local", "session:worker", "remote:http://r"):
        proofs.admit("exact", target)
    attempts = []

    def local(_run):
        attempts.append("local")
        raise sqlite3.OperationalError("proof disk failure")

    monkeypatch.setattr(app.state.executor_local, "cancel", local)
    monkeypatch.setattr(app.state.executor_sessions, "cancel_worker", lambda *a: attempts.append("session"))
    monkeypatch.setattr(
        executor,
        "_forward_cancel",
        lambda *a: (
            attempts.append("remote")
            or {
                "accepted": True,
                "terminated": True,
                "namespace_reset": False,
            }
        ),
    )
    with TestClient(app, raise_server_exceptions=False) as client:
        assert client.post("/runs/exact/cancel").status_code == 500
        assert set(attempts) == {"local", "session", "remote"}
        assert proofs.targets("exact")["local"]["terminated"] is False


def test_unconsumed_remote_stream_never_creates_execution_obligation(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    profile = SimpleNamespace(id="r-base", language="r", runner_url="http://r", available=True)
    monkeypatch.setattr(executor, "_execution_profiles", lambda: [profile])
    endpoint = next(route.endpoint for route in app.routes if getattr(route, "path", None) == "/execute/stream")
    endpoint(executor.ExecuteRequest(**_request(language="r", code="cat(1)")))
    assert app.state.executor_proofs.targets("exact") == {}
    app.state.executor_proofs.close()


def test_cancel_before_forward_admission_does_not_strand_a_never_dispatched_target(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    profile = SimpleNamespace(id="r-base", language="r", runner_url="http://r", available=True)
    monkeypatch.setattr(executor, "_execution_profiles", lambda: [profile])
    proofs = app.state.executor_proofs
    proofs.admit("exact", "local")
    original = app.state.executor_local.check_admission
    calls = 0

    def cancel_before_dispatch(run):
        nonlocal calls
        calls += 1
        if calls == 2:
            proofs.request_cancel(run)
        original(run)

    monkeypatch.setattr(app.state.executor_local, "check_admission", cancel_before_dispatch)
    with TestClient(app) as client:
        assert client.post("/execute", json=_request(language="r", code="cat(1)")).status_code == 409
        assert list(proofs.targets("exact")) == ["local"]


def test_remote_stream_records_target_immediately_before_transport(tmp_path, monkeypatch):
    from contextlib import contextmanager

    app = _app(tmp_path, monkeypatch)
    profile = SimpleNamespace(id="r-base", language="r", runner_url="http://r", available=True)
    monkeypatch.setattr(executor, "_execution_profiles", lambda: [profile])
    dispatched = []

    @contextmanager
    def transport(request, timeout):
        assert "remote:http://r" in app.state.executor_proofs.targets("exact")
        dispatched.append(request.full_url)
        yield iter([b"event: execution_completed\ndata: {}\n\n"])

    monkeypatch.setattr(executor.urllib_request, "urlopen", transport)
    with TestClient(app) as client:
        response = client.post("/execute/stream", json=_request(language="r", code="cat(1)"))
        assert response.status_code == 200
        assert dispatched == ["http://r/execute/stream"]


def test_failed_local_receipt_retry_does_not_signal_a_recyclable_pgid(tmp_path, monkeypatch):
    import sqlite3

    app = _app(tmp_path, monkeypatch)
    local = app.state.executor_local
    process = object()
    local.processes[process] = "exact"
    app.state.executor_proofs.admit("exact", "local")
    attempts = []
    monkeypatch.setattr(executor, "_terminate_process", lambda p: attempts.append(p) or True)
    finish = app.state.executor_proofs.finish_local
    monkeypatch.setattr(
        app.state.executor_proofs,
        "finish_local",
        lambda run: (_ for _ in ()).throw(
            sqlite3.OperationalError("commit failed"),
        ),
    )
    try:
        with pytest.raises(sqlite3.OperationalError):
            local.finish(process)
        monkeypatch.setattr(app.state.executor_proofs, "finish_local", finish)
        assert local.finish(process)
        assert attempts == [process]
    finally:
        app.state.executor_proofs.close()


def test_failed_worker_receipt_retry_uses_verified_handle_not_recycled_pgid(monkeypatch):
    import sqlite3

    from services.executor.app import sessions

    calls = []
    persist = []

    def quiesce(target):
        persist.append(target)
        if len(persist) == 1:
            raise sqlite3.OperationalError("commit failed")

    worker = sessions._Session(proofs=SimpleNamespace(quiesce_target=quiesce))
    worker.process = SimpleNamespace(is_alive=lambda: False)
    worker.worker_token = "exact-worker"
    worker.process_group_id = 99
    monkeypatch.setattr(sessions, "_kill_process_group", lambda pgid: calls.append(pgid))
    monkeypatch.setattr(sessions, "_wait_process_group_gone", lambda pgid: True)
    with pytest.raises(sqlite3.OperationalError):
        worker.terminate("cancelled")
    before = list(calls)
    assert worker.terminate("cancelled")
    assert calls == before
    assert persist == ["session:exact-worker", "session:exact-worker"]


def test_unreadable_journal_never_probes_current_config_as_a_run_destination(tmp_path, monkeypatch):
    import sqlite3

    app = _app(tmp_path, monkeypatch)
    proofs = app.state.executor_proofs
    proofs.admit("exact", "remote:http://old-record-only")
    monkeypatch.setattr(executor, "_execution_profiles", lambda: [SimpleNamespace(runner_url="http://unrelated-new")])
    destinations = []
    monkeypatch.setattr(executor, "_forward_cancel", lambda url, run: destinations.append(url) or {})
    monkeypatch.setattr(proofs, "targets", lambda run: (_ for _ in ()).throw(sqlite3.OperationalError("unreadable")))
    with TestClient(app, raise_server_exceptions=False) as client:
        assert client.post("/runs/exact/cancel").status_code == 500
        assert destinations == []


def test_unreadable_journal_only_contacts_an_exact_previously_admitted_destination(tmp_path, monkeypatch):
    import sqlite3
    from contextlib import contextmanager

    app = _app(tmp_path, monkeypatch)
    profile = SimpleNamespace(id="r-base", language="r", runner_url="http://exact-old", available=True)
    monkeypatch.setattr(executor, "_execution_profiles", lambda: [profile])

    @contextmanager
    def transport(request, timeout):
        yield SimpleNamespace(read=lambda: b'{"exit_code":0,"stdout":"ok"}')

    monkeypatch.setattr(executor.urllib_request, "urlopen", transport)
    destinations = []
    with TestClient(app, raise_server_exceptions=False) as client:
        assert client.post("/execute", json=_request(language="r", code="cat(1)")).status_code == 200
        profile.runner_url = "http://unrelated-new"
        monkeypatch.setattr(
            executor,
            "_forward_cancel",
            lambda url, run: (
                destinations.append(url)
                or {
                    "accepted": True,
                    "terminated": True,
                    "namespace_reset": False,
                }
            ),
        )
        monkeypatch.setattr(
            app.state.executor_proofs,
            "targets",
            lambda run: (_ for _ in ()).throw(
                sqlite3.OperationalError("unreadable"),
            ),
        )
        assert client.post("/runs/exact/cancel").status_code == 500
        assert destinations == ["http://exact-old"]


def test_session_admission_write_failure_never_spawns_worker_or_reserves_run(tmp_path, monkeypatch):
    import sqlite3

    app = _app(tmp_path, monkeypatch)
    proofs = app.state.executor_proofs
    admit = proofs.admit
    monkeypatch.setattr(proofs, "admit", lambda *a, **k: (_ for _ in ()).throw(sqlite3.OperationalError("disk failed")))
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post("/execute", json=_request(session_key="never-start"))
        assert response.status_code == 500
        worker = app.state.executor_sessions.sessions["never-start"]
        try:
            assert worker.process is None
            assert "exact" not in app.state.executor_sessions.run_sessions
            assert proofs.targets("exact") == {}
        finally:
            monkeypatch.setattr(proofs, "admit", admit)
        assert (
            client.post("/execute", json=_request(run_id="fresh", session_key="never-start")).json()["stdout"] == "3\n"
        )


def test_local_exec_start_failure_leaves_cancellable_non_started_target(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    monkeypatch.setattr(
        executor.subprocess, "Popen", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("executable"))
    )
    with TestClient(app, raise_server_exceptions=False) as client:
        assert client.post("/execute", json=_request()).status_code == 500
        assert app.state.executor_local.processes == {}
        assert client.post("/runs/exact/cancel").json()["terminated"] is True


@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.parametrize("receipt_failure", [False, True])
def test_timeout_uses_owner_once_and_never_resignals_verified_target(tmp_path, monkeypatch, streaming, receipt_failure):
    import sqlite3

    app = _app(tmp_path, monkeypatch)
    original_terminate = executor._terminate_process
    attempts = []

    def terminate(process):
        attempts.append(process)
        return original_terminate(process)

    monkeypatch.setattr(executor, "_terminate_process", terminate)
    finish = app.state.executor_proofs.finish_local
    writes = []

    def write(run):
        writes.append(run)
        if receipt_failure and len(writes) == 1:
            raise sqlite3.OperationalError("first commit failed")
        return finish(run)

    monkeypatch.setattr(app.state.executor_proofs, "finish_local", write)
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post(
            "/execute/stream" if streaming else "/execute",
            json=_request(
                code="import time;time.sleep(10)",
                timeout_seconds=1,
            ),
        )
        assert len(attempts) == 1
        assert attempts[0].poll() is not None
        assert app.state.executor_local.processes == {}
        if not receipt_failure:
            assert response.status_code == 200
            if not streaming:
                assert response.json()["timed_out"] is True


def test_failed_spawn_is_owned_for_cancellation_and_shutdown(tmp_path, monkeypatch):
    from services.executor.app import sessions

    app = _app(tmp_path, monkeypatch)
    original_context = sessions.multiprocessing.get_context

    def broken_start_context(method):
        context = original_context(method)
        original_process = context.Process

        def process(*args, **kwargs):
            worker = original_process(*args, **kwargs)
            worker.start = lambda: (_ for _ in ()).throw(OSError("spawn refused"))
            return worker

        return SimpleNamespace(Pipe=context.Pipe, Process=process)

    monkeypatch.setattr(sessions.multiprocessing, "get_context", broken_start_context)
    with TestClient(app, raise_server_exceptions=False) as client:
        assert client.post("/execute", json=_request(session_key="refused")).status_code == 500
        targets = app.state.executor_proofs.targets("exact")
        assert len(targets) == 1
        assert all(row["quiescent"] for row in targets.values())
        assert app.state.executor_sessions.sessions["refused"].process is None
        assert client.post("/runs/exact/cancel").json()["terminated"] is True
        assert app.state.executor_sessions.sessions["refused"].process is None


@pytest.mark.parametrize(
    "body",
    [
        {"run_id": "exact", "accepted": True, "terminated": "false"},
        {"run_id": "exact", "accepted": True, "terminated": "true"},
        {"run_id": "exact", "accepted": True, "terminated": 1},
        {"run_id": "exact", "accepted": True, "terminated": None},
        {"run_id": "exact", "accepted": "true", "terminated": True},
        {"run_id": "exact", "accepted": 1, "terminated": True},
        {"run_id": "exact", "accepted": False, "terminated": True},
        {"run_id": "exact", "accepted": True},
        {"run_id": "exact", "accepted": True, "terminated": True, "namespace_reset": "false"},
        {"run_id": "exact", "accepted": True, "terminated": True, "namespace_reset": 1},
        {"run_id": "exact", "accepted": True, "terminated": True, "cancelled": False},
        {"run_id": "exact", "accepted": True, "terminated": True, "cancelled": "true"},
        {"run_id": "other", "accepted": True, "terminated": True},
        {"accepted": True, "terminated": True},
        ["accepted", "terminated"],
        None,
    ],
)
def test_malformed_remote_receipt_never_commits_termination(tmp_path, monkeypatch, body):
    from contextlib import contextmanager

    app = _app(tmp_path, monkeypatch)
    app.state.executor_proofs.admit("exact", "remote:http://runner")

    @contextmanager
    def transport(request, timeout):
        assert request.full_url == "http://runner/runs/exact/cancel"
        yield SimpleNamespace(read=lambda: json.dumps(body).encode())

    monkeypatch.setattr(executor.urllib_request, "urlopen", transport)
    with TestClient(app) as client:
        ack = client.post("/runs/exact/cancel").json()
        assert ack["accepted"] is True
        assert ack["terminated"] is False
        assert app.state.executor_proofs.targets("exact")["remote:http://runner"]["terminated"] is False
    with TestClient(_app(tmp_path, monkeypatch)) as client:
        assert client.post("/runs/exact/cancel").json()["terminated"] is False


@pytest.mark.parametrize("namespace_reset", [False, True])
def test_exact_boolean_remote_receipt_is_durable(tmp_path, monkeypatch, namespace_reset):
    from contextlib import contextmanager

    app = _app(tmp_path, monkeypatch)
    app.state.executor_proofs.admit("exact", "remote:http://runner")
    body = {"run_id": "exact", "accepted": True, "terminated": True, "namespace_reset": namespace_reset}

    @contextmanager
    def transport(request, timeout):
        yield SimpleNamespace(read=lambda: json.dumps(body).encode())

    monkeypatch.setattr(executor.urllib_request, "urlopen", transport)
    with TestClient(app) as client:
        first = client.post("/runs/exact/cancel").json()
        assert first["terminated"] is True
        assert first["namespace_reset"] is namespace_reset
    with TestClient(_app(tmp_path, monkeypatch)) as client:
        assert client.post("/runs/exact/cancel").json() == first
