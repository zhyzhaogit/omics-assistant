import asyncio
import subprocess
import threading
import time

import pytest
from fastapi.testclient import TestClient

from services.executor.app import main as executor


def _wait_marker(path):
    deadline = time.monotonic() + 3
    while not path.exists() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert path.exists(), "Execution failed to reach the barrier"


def _start_thread(action):
    result = {}

    def run():
        try:
            result["value"] = action()
        except BaseException as exc:
            result["error"] = exc

    thread = threading.Thread(target=run)
    thread.start()
    return thread, result


def _join_thread(thread, result):
    thread.join(timeout=3)
    assert not thread.is_alive(), "Execution thread did not finish"
    if "error" in result:
        raise result["error"]
    return result["value"]


@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.parametrize("run_id", [None, "shutdown-local"])
def test_lifespan_stops_all_local_processes_and_descendants(tmp_path, monkeypatch, streaming, run_id):
    workspace = tmp_path / "local"
    workspace.mkdir()
    started = workspace / "started"
    late = workspace / "late"
    process_list = []
    original_popen = subprocess.Popen

    def track(*args, **kwargs):
        process = original_popen(*args, **kwargs)
        process_list.append(process)
        return process

    monkeypatch.setattr(executor.subprocess, "Popen", track)
    app = executor.create_app(workspace_root=str(tmp_path))
    request = executor.ExecuteRequest(
        language="python",
        workspace_path=str(workspace),
        run_id=run_id,
        timeout_seconds=10,
        code="import subprocess,time\nfrom pathlib import Path\nsubprocess.Popen(['bash','-c','sleep 1; touch late'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)\nPath('started').touch()\ntime.sleep(5)",
    )
    results = {}

    def run():
        if streaming:
            response = TestClient(app).post("/execute/stream", json=request.model_dump())
            assert response.status_code == 200
            assert "execution_completed" in response.text
            results["stream"] = response
        else:
            route = next(route for route in app.routes if getattr(route, "path", None) == "/execute")
            results["response"] = route.endpoint(request)

    thread = None

    async def exercise():
        nonlocal thread
        async with app.router.lifespan_context(app):
            thread, result = _start_thread(run)
            _wait_marker(started)
        _join_thread(thread, result)
        assert all(process.poll() is not None for process in process_list)
        time.sleep(1.1)
        assert not late.exists(), "Shutdown left a detached descendant alive"

    try:
        asyncio.run(exercise())
    finally:
        for process in process_list:
            executor._terminate_process(process)
        if thread is not None:
            thread.join(timeout=6)


def test_lifespan_closes_idle_session_worker_and_background_descendant(tmp_path):
    workspace = tmp_path / "idle"
    workspace.mkdir()
    session_key = "lifecycle-idle"
    process = None
    app = executor.create_app(workspace_root=str(tmp_path))
    try:
        with TestClient(app) as client:
            response = client.post(
                "/execute",
                json={
                    "language": "python",
                    "workspace_path": str(workspace),
                    "session_key": session_key,
                    "run_id": "idle-run",
                    "timeout_seconds": 5,
                    "code": "import subprocess\nsubprocess.Popen(['bash','-c','sleep 1; touch late'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)\nx=42",
                },
            )
            assert response.json()["exit_code"] == 0
            process = app.state.executor_sessions.sessions[session_key].process
            assert process.is_alive()
        process.join(timeout=1)
        assert not process.is_alive(), "Idle Python worker survived application shutdown"
        time.sleep(1.1)
        assert not (workspace / "late").exists()
        assert session_key not in app.state.executor_sessions.sessions
    finally:
        if session_key in app.state.executor_sessions.sessions:
            app.state.executor_sessions.sessions[session_key].terminate("test_cleanup")


@pytest.mark.parametrize("session_key", [None, "closed-session"])
def test_closed_application_rejects_execution_before_any_code_starts(tmp_path, session_key):
    workspace = tmp_path / "closed"
    workspace.mkdir()
    app = executor.create_app(workspace_root=str(tmp_path))
    with TestClient(app):
        pass
    response = TestClient(app).post(
        "/execute",
        json={
            "language": "python",
            "workspace_path": str(workspace),
            "session_key": session_key,
            "run_id": "after-close",
            "code": "from pathlib import Path; Path('must-not-start').touch()",
        },
    )
    assert response.status_code == 503
    assert not (workspace / "must-not-start").exists()


@pytest.mark.parametrize("session_key", [None, "cancel-proof-session"])
def test_exact_cancel_is_idempotent_after_registry_removal(tmp_path, session_key):
    workspace = tmp_path / "cancel"
    workspace.mkdir()
    result = {}
    run_id = f"cancel-proof-{session_key}"
    app = executor.create_app(workspace_root=str(tmp_path))
    with TestClient(app) as client:
        request = {
            "language": "python",
            "workspace_path": str(workspace),
            "session_key": session_key,
            "run_id": run_id,
            "timeout_seconds": 10,
            "code": "from pathlib import Path; import time; Path('started').touch(); time.sleep(5); Path('late').touch()",
        }
        thread, result = _start_thread(lambda: client.post("/execute", json=request))
        try:
            _wait_marker(workspace / "started")
            first = client.post(f"/runs/{run_id}/cancel").json()
            assert first["terminated"] is True
            response = _join_thread(thread, result)
            assert response.status_code == 200
            assert response.json()["cancelled"] is True
            repeated = client.post(f"/runs/{run_id}/cancel").json()
            assert repeated == first
            unknown = client.post("/runs/unknown-cancel-proof/cancel").json()
            assert unknown["terminated"] is False
            assert unknown["accepted"] is False
            # A cancelled run cannot execute another tool step, even in a different profile.
            retry = client.post(
                "/execute", json={**request, "code": "from pathlib import Path; Path('replayed').touch()"}
            )
            assert retry.status_code == 409
            assert not (workspace / "replayed").exists()
        finally:
            client.post(f"/runs/{run_id}/cancel")
            thread.join(timeout=6)


@pytest.mark.parametrize("streaming", [False, True])
def test_successful_local_completion_cleans_detached_stdio_descendants(tmp_path, streaming):
    workspace = tmp_path / "complete"
    workspace.mkdir()
    with TestClient(executor.create_app(workspace_root=str(tmp_path))) as client:
        response = client.post(
            "/execute/stream" if streaming else "/execute",
            json={
                "language": "python",
                "workspace_path": str(workspace),
                "run_id": "complete",
                "code": "import subprocess; subprocess.Popen(['bash','-c','sleep 1; touch late'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL); print('done')",
            },
        )
        assert response.status_code == 200
        if streaming:
            assert '"exit_code": 0' in response.text
        else:
            assert response.json()["exit_code"] == 0
        time.sleep(1.1)
        assert not (workspace / "late").exists()
        # Ordinary completion is not explicit-cancellation proof.
        assert client.post("/runs/complete/cancel").json()["terminated"] is False


def test_spawn_and_shutdown_are_one_admission_boundary(tmp_path, monkeypatch):
    workspace = tmp_path / "race"
    workspace.mkdir()
    spawn_entered = threading.Event()
    release_spawn = threading.Event()
    shutdown_entered = threading.Event()
    original_popen = subprocess.Popen
    processes = []

    def delayed_popen(*args, **kwargs):
        spawn_entered.set()
        assert release_spawn.wait(3)
        process = original_popen(*args, **kwargs)
        processes.append(process)
        return process

    monkeypatch.setattr(executor.subprocess, "Popen", delayed_popen)
    app = executor.create_app(workspace_root=str(tmp_path))
    client = TestClient(app)
    request_thread, request_result = _start_thread(
        lambda: client.post(
            "/execute",
            json={
                "language": "python",
                "workspace_path": str(workspace),
                "code": "import time; from pathlib import Path; time.sleep(1); Path('late').touch()",
            },
        )
    )

    async def shutdown():
        async with app.router.lifespan_context(app):
            shutdown_entered.set()

    shutdown_thread = None
    try:
        assert spawn_entered.wait(2)
        shutdown_thread, shutdown_result = _start_thread(lambda: asyncio.run(shutdown()))
        assert shutdown_entered.wait(2)
        time.sleep(0.05)
        release_spawn.set()
        _join_thread(shutdown_thread, shutdown_result)
        response = _join_thread(request_thread, request_result)
        assert response.status_code == 200
        time.sleep(1.1)
        assert not (workspace / "late").exists(), "Code escaped the shutdown snapshot"
    finally:
        release_spawn.set()
        for process in processes:
            executor._terminate_process(process)
        request_thread.join(timeout=3)
        if shutdown_thread is not None:
            shutdown_thread.join(timeout=3)


def test_unconfirmed_local_cancel_retains_exact_retry_target(tmp_path, monkeypatch):
    workspace = tmp_path / "unconfirmed"
    workspace.mkdir()
    app = executor.create_app(workspace_root=str(tmp_path))
    original_terminate = executor._terminate_process
    with TestClient(app) as client:
        thread, result = _start_thread(
            lambda: client.post(
                "/execute",
                json={
                    "language": "python",
                    "workspace_path": str(workspace),
                    "run_id": "retry-target",
                    "code": "from pathlib import Path; import time; Path('started').touch(); time.sleep(5)",
                },
            )
        )
        try:
            _wait_marker(workspace / "started")
            monkeypatch.setattr(executor, "_terminate_process", lambda process: False)
            first = client.post("/runs/retry-target/cancel").json()
            assert first["accepted"] is True
            assert first["terminated"] is False
            assert client.post("/runs/retry-target/cancel").json() == first
            monkeypatch.setattr(executor, "_terminate_process", original_terminate)
            assert client.post("/runs/retry-target/cancel").json()["terminated"] is True
            assert _join_thread(thread, result).json()["cancelled"] is True
        finally:
            monkeypatch.setattr(executor, "_terminate_process", original_terminate)
            client.post("/runs/retry-target/cancel")
            thread.join(timeout=6)


@pytest.mark.parametrize("session_key", [None, "isolated-worker"])
def test_shutdown_of_one_application_does_not_stop_another(tmp_path, session_key):
    workspace = tmp_path / "isolated"
    workspace.mkdir()
    first = executor.create_app(workspace_root=str(tmp_path))
    second = executor.create_app(workspace_root=str(tmp_path))
    with TestClient(second) as client:
        thread, result = _start_thread(
            lambda: client.post(
                "/execute",
                json={
                    "language": "python",
                    "workspace_path": str(workspace),
                    "session_key": session_key,
                    "run_id": "isolated-run",
                    "code": "from pathlib import Path; import time; Path('started').touch(); time.sleep(0.5); print('survived')",
                },
            )
        )
        try:
            _wait_marker(workspace / "started")
            with TestClient(first):
                pass
            response = _join_thread(thread, result)
            assert response.status_code == 200
            assert response.json()["exit_code"] == 0
            assert "survived" in response.json()["stdout"]
        finally:
            client.post("/runs/isolated-run/cancel")
            thread.join(timeout=3)


def test_lifespan_cleanup_runs_when_context_exits_with_an_error(tmp_path):
    workspace = tmp_path / "exception"
    workspace.mkdir()
    app = executor.create_app(workspace_root=str(tmp_path))
    workers = []

    async def fail_in_lifespan():
        async with app.router.lifespan_context(app):
            response = TestClient(app).post(
                "/execute",
                json={
                    "language": "python",
                    "workspace_path": str(workspace),
                    "session_key": "exception-session",
                    "code": "x = 1",
                },
            )
            assert response.json()["exit_code"] == 0
            workers.append(app.state.executor_sessions.sessions["exception-session"].process)
            raise ValueError("context failed")

    with pytest.raises(ValueError, match="context failed"):
        asyncio.run(fail_in_lifespan())
    workers[0].join(timeout=1)
    assert not workers[0].is_alive()
    assert not app.state.executor_sessions.sessions


def test_local_cancel_proof_cache_is_bounded_and_does_not_invent_evicted_proof(tmp_path, monkeypatch):
    monkeypatch.setattr(executor, "MAX_CANCEL_OUTCOMES", 2)
    registry = executor._LocalExecutions()
    for run_id in ("old", "middle", "new"):
        registry._remember_cancel(run_id)
    assert registry.was_cancelled("old") is False
    assert registry.cancel("old")["terminated"] is False
    assert registry.cancel("middle")["terminated"] is True
    assert registry.cancel("new")["terminated"] is True


@pytest.mark.parametrize("streaming", [False, True])
def test_unconfirmed_completion_never_emits_a_terminal_success(tmp_path, monkeypatch, streaming):
    workspace = tmp_path / "unconfirmed-completion"
    workspace.mkdir()
    app = executor.create_app(workspace_root=str(tmp_path))
    original_terminate = executor._terminate_process
    client = TestClient(app, raise_server_exceptions=False)
    monkeypatch.setattr(executor, "_terminate_process", lambda _process: False)
    try:
        response = client.post(
            "/execute/stream" if streaming else "/execute",
            json={
                "language": "python",
                "workspace_path": str(workspace),
                "run_id": "not-cleaned",
                "code": "print('leader finished')",
            },
        )
        if streaming:
            assert "execution_completed" not in response.text
        else:
            assert response.status_code == 503
        assert app.state.executor_local.processes, "Lost the exact retry handle"
        assert client.post("/runs/not-cleaned/cancel").json()["terminated"] is False
    finally:
        monkeypatch.setattr(executor, "_terminate_process", original_terminate)
        app.state.executor_local.shutdown()


@pytest.mark.parametrize("session_key", [None, "late-stream-session"])
def test_lazy_stream_rejects_closed_admission_without_claiming_execution_started(tmp_path, session_key):
    workspace = tmp_path / "lazy-stream"
    workspace.mkdir()
    app = executor.create_app(workspace_root=str(tmp_path))
    route = next(route for route in app.routes if getattr(route, "path", None) == "/execute/stream")
    response = route.endpoint(
        executor.ExecuteRequest(
            language="python",
            workspace_path=str(workspace),
            session_key=session_key,
            code="from pathlib import Path; Path('must-not-run').touch()",
        )
    )

    async def consume():
        async with app.router.lifespan_context(app):
            pass
        return [chunk async for chunk in response.body_iterator]

    chunks = asyncio.run(consume())
    assert chunks
    assert "event: error" in "".join(chunks)
    assert "execution_started" not in "".join(chunks)
    assert not (workspace / "must-not-run").exists()


def test_forwarded_cancel_proof_survives_runner_unavailability(tmp_path, monkeypatch):
    from types import SimpleNamespace

    profile = SimpleNamespace(id="r-base", language="r", runner_url="http://runner", available=True)
    monkeypatch.setattr(executor, "_execution_profiles", lambda: [profile])
    acknowledgements = iter(
        [
            {"accepted": True, "terminated": True, "namespace_reset": True},
            {"accepted": False, "terminated": False, "namespace_reset": False},
        ]
    )
    monkeypatch.setattr(executor, "_forward_cancel", lambda _url, _id: next(acknowledgements))
    with TestClient(executor.create_app(workspace_root=str(tmp_path))) as client:
        first = client.post("/runs/remote-cancel/cancel").json()
        assert first["terminated"] is True
        assert first["namespace_reset"] is True
        assert client.post("/runs/remote-cancel/cancel").json() == first
        retry = client.post(
            "/execute",
            json={
                "language": "r",
                "workspace_path": "remote",
                "run_id": "remote-cancel",
                "code": "cat('no replay')",
            },
        )
        assert retry.status_code == 409


def test_forwarded_lazy_stream_does_not_contact_runner_after_app_closure(tmp_path, monkeypatch):
    from types import SimpleNamespace

    profile = SimpleNamespace(id="r-base", language="r", runner_url="http://runner", available=True)
    monkeypatch.setattr(executor, "_execution_profiles", lambda: [profile])
    contacted = []

    def urlopen(*args, **kwargs):
        contacted.append(True)
        raise RuntimeError("must not contact runner")

    monkeypatch.setattr(executor.urllib_request, "urlopen", urlopen)
    app = executor.create_app(workspace_root=str(tmp_path))
    route = next(route for route in app.routes if getattr(route, "path", None) == "/execute/stream")
    response = route.endpoint(executor.ExecuteRequest(language="r", code="cat('test')", workspace_path="remote"))

    async def consume():
        async with app.router.lifespan_context(app):
            pass
        return [chunk async for chunk in response.body_iterator]

    chunks = asyncio.run(consume())
    assert not contacted
    assert "event: error" in "".join(chunks)
    assert "execution_started" not in "".join(chunks)


def test_unconfirmed_session_run_cannot_transfer_its_retry_handle_to_new_work(tmp_path, monkeypatch):
    from services.executor.app import sessions

    workspace = tmp_path / "session-unconfirmed"
    workspace.mkdir()
    app = executor.create_app(workspace_root=str(tmp_path))
    original_wait = sessions._wait_process_group_gone
    with TestClient(app) as client:
        payload = {
            "language": "python",
            "workspace_path": str(workspace),
            "session_key": "pending-session",
            "run_id": "pending-old",
            "code": "from pathlib import Path; import time; Path('started').touch(); time.sleep(5)",
        }
        thread, result = _start_thread(lambda: client.post("/execute", json=payload))
        try:
            _wait_marker(workspace / "started")
            monkeypatch.setattr(sessions, "_wait_process_group_gone", lambda _pgid: False)
            assert client.post("/runs/pending-old/cancel").json()["terminated"] is False
            _join_thread(thread, result)
            # A retry handle is bound to its old run, never a replacement worker.
            monkeypatch.setattr(sessions, "_wait_process_group_gone", original_wait)
            new = client.post("/execute", json={**payload, "run_id": "new-run", "code": "x = 42"})
            assert new.status_code in (409, 503)
            assert client.post("/runs/pending-old/cancel").json()["terminated"] is True
            assert (
                client.post("/execute", json={**payload, "run_id": "new-run", "code": "x = 42"}).json()["exit_code"]
                == 0
            )
            assert client.post("/runs/pending-old/cancel").json()["terminated"] is True
            assert (
                client.post("/execute", json={**payload, "run_id": "new-read", "code": "print(x)"})
                .json()["stdout"]
                .strip()
                == "42"
            )
        finally:
            monkeypatch.setattr(sessions, "_wait_process_group_gone", original_wait)
            client.post("/runs/pending-old/cancel")
            thread.join(timeout=6)


def test_session_cancel_after_first_stream_chunk_prevents_code_from_starting(tmp_path):
    workspace = tmp_path / "first-chunk"
    workspace.mkdir()
    app = executor.create_app(workspace_root=str(tmp_path))
    stream_route = next(route for route in app.routes if getattr(route, "path", None) == "/execute/stream")
    cancel_route = next(route for route in app.routes if getattr(route, "path", None) == "/runs/{run_id}/cancel")
    response = stream_route.endpoint(
        executor.ExecuteRequest(
            language="python",
            workspace_path=str(workspace),
            session_key="first-chunk-session",
            run_id="first-chunk-run",
            code="from pathlib import Path; Path('must-not-run').touch()",
        )
    )

    async def exercise():
        async with app.router.lifespan_context(app):
            chunk = await anext(response.body_iterator)
            assert "event: execution_started" in chunk
            ack = cancel_route.endpoint("first-chunk-run")
            assert ack["accepted"] is True
            chunks = [chunk async for chunk in response.body_iterator]
            assert any('"cancelled": true' in chunk for chunk in chunks)
            assert not (workspace / "must-not-run").exists()

    asyncio.run(exercise())


@pytest.mark.parametrize("session_key", [None, "abandoned-session"])
def test_closing_stream_after_first_chunk_releases_its_exact_execution(tmp_path, session_key):
    workspace = tmp_path / "abandoned"
    workspace.mkdir()
    app = executor.create_app(workspace_root=str(tmp_path))
    if session_key:
        generator = executor._stream_session_execute(
            sessions=app.state.executor_sessions,
            check_admission=app.state.executor_sessions.check_admission,
            request=executor.ExecuteRequest(
                language="python",
                workspace_path=str(workspace),
                session_key=session_key,
                run_id="abandoned",
                code="import time; time.sleep(5)",
            ),
            profile_id="python-general",
            workspace=workspace,
            output_limit=1000,
        )
    else:
        request = executor.ExecuteRequest(
            language="python", workspace_path=str(workspace), run_id="abandoned", code="import time; time.sleep(5)"
        )
        generator = executor._stream_local_execute(
            local=app.state.executor_local,
            request=request,
            command=executor._command_for("python", request.code),
            profile_id="python-general",
            workspace=workspace,
            output_limit=1000,
        )
    try:
        assert "event: execution_started" in next(generator)
        generator.close()
        assert not app.state.executor_local.processes
        if session_key:
            assert app.state.executor_sessions.sessions[session_key].process is None
            assert "abandoned" not in app.state.executor_sessions.run_sessions
    finally:
        app.state.executor_local.shutdown()
        app.state.executor_sessions.shutdown()


@pytest.mark.parametrize("streaming", [False, True])
def test_unconfirmed_session_timeout_never_emits_terminal_completion(tmp_path, monkeypatch, streaming):
    from services.executor.app import sessions

    workspace = tmp_path / "session-timeout"
    workspace.mkdir()
    app = executor.create_app(workspace_root=str(tmp_path))
    client = TestClient(app, raise_server_exceptions=False)
    original_wait = sessions._wait_process_group_gone
    monkeypatch.setattr(sessions, "_wait_process_group_gone", lambda _pgid: False)
    try:
        response = client.post(
            "/execute/stream" if streaming else "/execute",
            json={
                "language": "python",
                "workspace_path": str(workspace),
                "session_key": "unconfirmed-timeout-session",
                "run_id": "unconfirmed-timeout",
                "timeout_seconds": 1,
                "code": "import time; time.sleep(5)",
            },
        )
        if streaming:
            assert "execution_completed" not in response.text
            assert '"status_code": 503' in response.text
            assert '"error_code": "executor_execution_failed"' in response.text
            assert "executor_execution_rejected" not in response.text
        else:
            assert response.status_code == 503
        assert "unconfirmed-timeout" in app.state.executor_sessions.run_sessions
        monkeypatch.setattr(sessions, "_wait_process_group_gone", original_wait)
        assert client.post("/runs/unconfirmed-timeout/cancel").json()["terminated"] is True
    finally:
        monkeypatch.setattr(sessions, "_wait_process_group_gone", original_wait)
        app.state.executor_sessions.shutdown()
