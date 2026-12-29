"""Tests for U-14: streaming Python worker, ARG_MAX, tombstones, pruning, R profiles, MCP pool, and retries."""

from __future__ import annotations

import json
import os
import signal
import sys
import textwrap
import time
from collections import OrderedDict
from unittest.mock import Mock

import pytest
import requests
from fastapi.testclient import TestClient

from services import chem_mcp, mcp_registry
from services.executor.app import main as executor_main
from services.executor.app import profiles as executor_profiles
from services.executor.app import sessions as executor_sessions
from services.executor.app.stop_proofs import StopProofStore


def test_session_stream_emits_stdout_incrementally_before_completion(tmp_path):
    workspace = tmp_path / "ws-stream"
    workspace.mkdir()
    app = executor_main.create_app(workspace_root=str(tmp_path))
    request = executor_main.ExecuteRequest(
        language="python",
        code=("import time\nprint('tick-1', flush=True)\ntime.sleep(0.5)\nprint('tick-2', flush=True)\n"),
        workspace_path=str(workspace),
        timeout_seconds=10,
        session_key="live-stream",
        run_id="live-stream-run",
    )
    stream = executor_main._stream_session_execute(
        sessions=app.state.executor_sessions,
        check_admission=app.state.executor_sessions.check_admission,
        request=request,
        profile_id="python-general",
        workspace=workspace,
        output_limit=4096,
    )
    timestamps: dict[str, float] = {}
    try:
        for chunk in stream:
            now = time.monotonic()
            if chunk.startswith("event: execution_stdout"):
                if "tick-1" in chunk and "tick-1" not in timestamps:
                    timestamps["tick-1"] = now
                if "tick-2" in chunk and "tick-2" not in timestamps:
                    timestamps["tick-2"] = now
            elif chunk.startswith("event: execution_completed"):
                timestamps["completed"] = now
    finally:
        app.state.executor_sessions.shutdown()

    assert {"tick-1", "tick-2", "completed"} <= set(timestamps)
    assert timestamps["tick-2"] - timestamps["tick-1"] >= 0.35
    assert timestamps["completed"] - timestamps["tick-1"] >= 0.35


def test_session_print_loop_hits_bounded_output_cap(tmp_path):
    workspace = tmp_path / "ws-cap"
    workspace.mkdir()
    app = executor_main.create_app(workspace_root=str(tmp_path), max_output_bytes=128)
    with TestClient(app) as client:
        response = client.post(
            "/execute",
            json={
                "language": "python",
                "code": "for i in range(10000):\n    print('A' * 30)",
                "workspace_path": str(workspace),
                "timeout_seconds": 10,
                "session_key": "cap-session",
            },
        )
    assert response.status_code == 200
    body = response.json()
    assert body["exit_code"] == 0
    assert body["stdout_truncated"] is True
    assert body["stderr_truncated"] is False
    assert body["stdout"].endswith("\n[truncated]\n")
    assert len(body["stdout"].encode("utf-8")) <= 128 + len(b"\n[truncated]\n")


def test_session_system_exit_preserves_worker_namespace(tmp_path):
    workspace = tmp_path / "ws-sysexit"
    workspace.mkdir()
    app = executor_main.create_app(workspace_root=str(tmp_path))
    base = {
        "language": "python",
        "workspace_path": str(workspace),
        "timeout_seconds": 5,
        "session_key": "sysexit-session",
    }
    with TestClient(app) as client:
        assert client.post("/execute", json={**base, "code": "kept_value = 99"}).json()["exit_code"] == 0
        exit_zero = client.post("/execute", json={**base, "code": "raise SystemExit(0)"}).json()
        assert exit_zero["exit_code"] == 0
        assert exit_zero["namespace_reset"] is False

        exit_two = client.post("/execute", json={**base, "code": "raise SystemExit(2)"}).json()
        assert exit_two["exit_code"] == 2
        assert exit_two["namespace_reset"] is False

        exit_msg = client.post("/execute", json={**base, "code": "raise SystemExit('bye')"}).json()
        assert exit_msg["exit_code"] == 1
        assert "bye" in exit_msg["stderr"]
        assert exit_msg["namespace_reset"] is False

        after = client.post("/execute", json={**base, "code": "print(kept_value)"}).json()
        assert after["exit_code"] == 0
        assert after["stdout"].strip() == "99"


def test_session_exception_returns_concise_traceback_with_line_numbers(tmp_path):
    workspace = tmp_path / "ws-tb"
    workspace.mkdir()
    app = executor_main.create_app(workspace_root=str(tmp_path))
    code = "def inner():\n    return 1 / 0\n\ndef outer():\n    return inner()\n\nouter()\n"
    with TestClient(app) as client:
        body = client.post(
            "/execute",
            json={
                "language": "python",
                "code": code,
                "workspace_path": str(workspace),
                "timeout_seconds": 5,
                "session_key": "tb-session",
            },
        ).json()
    assert body["exit_code"] == 1
    assert "ZeroDivisionError" in body["stderr"]
    assert "Traceback (most recent call last):" in body["stderr"]
    assert "line 2" in body["stderr"]
    assert "line 7" in body["stderr"]


def test_local_large_script_avoids_arg_max_and_cleans_up(tmp_path):
    workspace = tmp_path / "ws-large"
    workspace.mkdir()
    payload_text = "x" * 135_000
    large_code = f"data = {payload_text!r}\nprint(len(data))\n"
    app = executor_main.create_app(workspace_root=str(tmp_path))
    with TestClient(app) as client:
        sync_resp = client.post(
            "/execute",
            json={
                "language": "python",
                "code": large_code,
                "workspace_path": str(workspace),
                "timeout_seconds": 10,
            },
        )
        assert sync_resp.status_code == 200
        assert sync_resp.json()["exit_code"] == 0
        assert sync_resp.json()["stdout"].strip() == "135000"

        stream_resp = client.post(
            "/execute/stream",
            json={
                "language": "python",
                "code": large_code,
                "workspace_path": str(workspace),
                "timeout_seconds": 10,
            },
        )
        assert stream_resp.status_code == 200
        assert "135000" in stream_resp.text
        assert "execution_completed" in stream_resp.text

    leftover = list(workspace.glob(".biomni-exec-*"))
    assert leftover == []


def test_session_registry_env_max_sessions_and_bounded_tombstones(monkeypatch, tmp_path):
    monkeypatch.setenv("BIOMNI_EXECUTOR_MAX_SESSIONS", "3")
    registry = executor_sessions.SessionRegistry(max_reset_tombstones=2)
    assert registry._max_sessions == 3
    assert isinstance(registry.session_reset_tombstones, OrderedDict)

    for idx in range(5):
        key = executor_sessions._pool_key(f"s-{idx}", tmp_path)
        registry._remember_tombstone_locked(key, "evicted")
    assert len(registry.session_reset_tombstones) == 2
    assert [key[0] for key in registry.session_reset_tombstones] == ["s-3", "s-4"]

    # Confirm real LRU eviction respects BIOMNI_EXECUTOR_MAX_SESSIONS=3.
    registry.session_reset_tombstones.clear()
    base = {
        "language": "python",
        "workspace_path": str(tmp_path),
        "timeout_seconds": 5,
    }
    app = executor_main.create_app(workspace_root=str(tmp_path))
    ws = tmp_path / "ws-lru"
    ws.mkdir()
    with TestClient(app) as client:
        for idx in range(4):
            resp = client.post(
                "/execute", json={**base, "workspace_path": str(ws), "session_key": f"s-{idx}", "code": f"v = {idx}"}
            )
            assert resp.status_code == 200
            assert resp.json()["exit_code"] == 0
        assert len(app.state.executor_sessions._pool) == 3
        assert "s-0" in [key[0] for key in app.state.executor_sessions.session_reset_tombstones]
    registry.shutdown()

    monkeypatch.setenv("BIOMNI_EXECUTOR_MAX_SESSIONS", "0")
    with pytest.raises(ValueError, match="BIOMNI_EXECUTOR_MAX_SESSIONS"):
        executor_sessions.SessionRegistry()


def test_stop_proofs_prune_terminated_preserves_active_and_latest(tmp_path):
    store = StopProofStore(tmp_path / "state")
    try:
        store.admit("active-local", "local")
        store.admit("quiescent-only", "local")
        store.finish_local("quiescent-only")
        for idx in range(5):
            run_id = f"done-{idx}"
            store.admit(run_id, "local")
            store.confirm(run_id, "local")

        deleted = store.prune_terminated(keep_latest=2)
        assert deleted == 3
        assert store.targets("active-local")["local"]["terminated"] is False
        assert store.targets("quiescent-only")["local"]["terminated"] is False
        assert store.targets("done-0") == {}
        assert store.targets("done-1") == {}
        assert store.targets("done-2") == {}
        assert store.targets("done-3")["local"]["terminated"] is True
        assert store.targets("done-4")["local"]["terminated"] is True
    finally:
        store.close()


def test_profiles_detects_installed_r_packages_with_caching(monkeypatch):
    executor_profiles.detect_installed_r_packages.cache_clear()
    calls = 0

    def fake_run(command, **_kwargs):
        nonlocal calls
        calls += 1
        assert command[0] == "/fake/Rscript"
        return Mock(returncode=0, stdout="base\nstats\nDESeq2\nggplot2\nunlistedPkg\n")

    monkeypatch.setattr(executor_profiles.subprocess, "run", fake_run)
    first = executor_profiles.detect_installed_r_packages("/fake/Rscript")
    second = executor_profiles.detect_installed_r_packages("/fake/Rscript")
    assert first == ("base", "stats", "DESeq2", "ggplot2")
    assert second == first
    assert calls == 1
    executor_profiles.detect_installed_r_packages.cache_clear()


def test_mcp_session_pool_reuses_process_and_recovers_after_error(tmp_path):
    server_script = tmp_path / "echo_mcp.py"
    server_script.write_text(
        textwrap.dedent(
            """
            import os
            from mcp.server.fastmcp import FastMCP

            server = FastMCP("pool-test")

            @server.tool()
            def get_pid() -> int:
                return os.getpid()

            @server.tool()
            def slow() -> str:
                import time

                time.sleep(15)
                return "late"

            if __name__ == "__main__":
                server.run()
            """
        ),
        encoding="utf-8",
    )
    spec = mcp_registry.McpServerSpec(
        name="pool-test",
        command=(sys.executable, str(server_script)),
        allowed_tools=("get_pid", "boom", "slow"),
        timeout_seconds=15.0,
    )
    pool = mcp_registry._McpSessionPool(max_sessions=2, idle_ttl_seconds=60.0)
    try:
        first = pool.call_sync(spec, "get_pid")
        second = pool.call_sync(spec, "get_pid")
        pid1 = json.loads(first["result"]["content"][0]["text"])
        pid2 = json.loads(second["result"]["content"][0]["text"])
        assert pid1 == pid2

        # External crash: pool discards dead entry and next call spawns a fresh worker.
        os.kill(pid1, signal.SIGKILL)
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            try:
                os.kill(pid1, 0)
            except ProcessLookupError:
                break
            time.sleep(0.02)

        try:
            recovered = pool.call_sync(spec, "get_pid")
        except Exception:
            recovered = pool.call_sync(spec, "get_pid")
        pid3 = json.loads(recovered["result"]["content"][0]["text"])
        assert pid3 != pid1

        # Timeout tears down broken session (killing child process group) and recovers.
        short_spec = mcp_registry.McpServerSpec(
            name="pool-test",
            command=(sys.executable, str(server_script)),
            allowed_tools=("get_pid", "slow"),
            # This deadline includes a cold FastMCP import on both new workers.
            timeout_seconds=5.0,
        )
        timeout_pid = json.loads(pool.call_sync(short_spec, "get_pid")["result"]["content"][0]["text"])
        with pytest.raises(TimeoutError):
            pool.call_sync(short_spec, "slow")
        after_timeout_pid = json.loads(pool.call_sync(short_spec, "get_pid")["result"]["content"][0]["text"])
        assert after_timeout_pid != timeout_pid
    finally:
        pool.close_all()


def test_chem_mcp_get_with_retry_handles_429_503_and_request_exception(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr(chem_mcp.time, "sleep", sleeps.append)

    def make_response(status_code: int, *, headers: dict[str, str] | None = None, payload: dict | None = None):
        resp = Mock()
        resp.status_code = status_code
        resp.headers = headers or {}
        resp.json.return_value = payload or {"ok": True}
        if status_code >= 400:
            err = requests.HTTPError(f"HTTP {status_code}")
            resp.raise_for_status.side_effect = err
        else:
            resp.raise_for_status.return_value = None
        return resp

    sequence = iter(
        [
            make_response(429, headers={"Retry-After": "9"}),
            make_response(503),
            make_response(200, payload={"ok": "recovered"}),
        ]
    )
    monkeypatch.setattr(chem_mcp.requests, "get", lambda *_a, **_k: next(sequence))
    result = chem_mcp._get_with_retry("https://example.test/api", max_retries=2)
    assert result.json() == {"ok": "recovered"}
    assert sleeps == [5.0, 1.5]

    sleeps.clear()
    net_calls = 0

    def flaky_get(*_a, **_k):
        nonlocal net_calls
        net_calls += 1
        if net_calls == 1:
            raise requests.ConnectionError("transient reset")
        return make_response(200, payload={"ok": "after-net-err"})

    monkeypatch.setattr(chem_mcp.requests, "get", flaky_get)
    assert chem_mcp._get_with_retry("https://example.test/net", max_retries=2).json() == {"ok": "after-net-err"}
    assert sleeps == [0.5]
