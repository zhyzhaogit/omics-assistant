"""Tests for Track 1: per-tenant UID isolation, permissions, umask, env_manager, proxy bypass, and Compose hardening."""

from __future__ import annotations

import http.server
import json
import os
import stat
import threading
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from omics_assistant.agent.executor_client import (
    DEFAULT_SINGLE_USER_UID,
    TENANT_UID_MAX,
    TENANT_UID_MIN,
    ExecutorClient,
    tenant_uid_for_user,
    validate_tenant_uid,
)
from services.executor.app import env_manager as env_mod
from services.executor.app import main as executor_main
from services.executor.app import python_worker
from services.executor.app.env_manager import ProjectEnvManager
from services.executor.app.sessions import SessionRegistry, _pool_key
from services.fusion_api.app.artifact_helpers import _ensure_workspace_dir, prepare_retry_workspace
from services.fusion_api.app.main_models import ChatSession

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_tenant_uid_mapping_is_deterministic_and_bounded():
    assert tenant_uid_for_user(None) == DEFAULT_SINGLE_USER_UID
    assert tenant_uid_for_user("") == DEFAULT_SINGLE_USER_UID
    assert tenant_uid_for_user("user-local-dev") == DEFAULT_SINGLE_USER_UID

    uid_a = tenant_uid_for_user("user-alice-001")
    uid_b = tenant_uid_for_user("user-bob-002")
    assert uid_a == tenant_uid_for_user("user-alice-001")
    assert TENANT_UID_MIN <= uid_a <= TENANT_UID_MAX
    assert TENANT_UID_MIN <= uid_b <= TENANT_UID_MAX
    assert uid_a != uid_b

    assert validate_tenant_uid(None) is None
    assert validate_tenant_uid(1000) == 1000
    assert validate_tenant_uid(20000) == 20000
    assert validate_tenant_uid(59999) == 59999
    for bad in (0, 1, 999, 1001, 19999, 60000, -1, True):
        with pytest.raises(ValueError):
            validate_tenant_uid(bad)  # type: ignore[arg-type]


def test_execute_and_install_requests_reject_privileged_tenant_uids(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "sess-1").mkdir()
    app = executor_main.create_app(workspace_root=str(root), envs_root=str(tmp_path / "envs"))
    with TestClient(app) as client:
        for bad_uid in (0, 500, 1001, 19999, 60000):
            resp = client.post(
                "/execute",
                json={
                    "language": "python",
                    "code": "print(1)",
                    "workspace_path": "sess-1",
                    "tenant_uid": bad_uid,
                },
            )
            assert resp.status_code == 422, f"Expected 422 for tenant_uid={bad_uid}"

            inst = client.post(
                "/envs/proj-1/packages",
                json={"ecosystem": "python", "packages": ["humanize"], "tenant_uid": bad_uid},
            )
            assert inst.status_code == 422, f"Expected 422 for install tenant_uid={bad_uid}"


def test_session_pool_key_isolates_python_workers_by_tenant_uid(tmp_path):
    ws = tmp_path / "workspace" / "shared-name"
    ws.mkdir(parents=True)
    assert _pool_key("sess-x", ws, "env-1", 0, 20001) != _pool_key("sess-x", ws, "env-1", 0, 20002)

    registry = SessionRegistry()
    try:
        r1 = registry.execute(
            "sess-x",
            "secret_token = 'alice-only'\nprint(secret_token)",
            ws,
            10,
            10000,
            executor_main._truncate_output,
            tenant_uid=20001,
        )
        assert r1["exit_code"] == 0
        assert "alice-only" in r1["stdout"]

        # Same session_key + workspace under a different tenant_uid must NOT share worker namespace.
        r2 = registry.execute(
            "sess-x",
            "print('secret_token' in globals())",
            ws,
            10,
            10000,
            executor_main._truncate_output,
            tenant_uid=20002,
        )
        assert r2["exit_code"] == 0
        assert r2["stdout"].strip() == "False"
        assert registry.pool_stats()["active_sessions"] == 2
    finally:
        registry.shutdown()


def test_workspace_permissions_root_0711_fusion_0750_and_prepare_workspace_2770(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir()
    # Fusion API creates new session dir with 0o750
    sess_dir = _ensure_workspace_dir(root, "sess-alice")
    assert stat.S_IMODE(sess_dir.stat().st_mode) == 0o750
    (sess_dir / "results").mkdir()
    (sess_dir / ".scratch").mkdir()

    chown_calls: list[tuple[Path, int, int]] = []

    def fake_chown(path, uid, gid, **kwargs):
        chown_calls.append((Path(path), int(uid), int(gid)))

    monkeypatch.setattr(executor_main, "_durable_execution_identity", lambda _s, _w: (1000, 1000))
    monkeypatch.setattr(executor_main.os, "chown", fake_chown)

    app = executor_main.create_app(
        workspace_root=str(root),
        state_root=str(tmp_path / "private"),
        envs_root=str(tmp_path / "envs"),
    )
    # Top-level workspace root hardened to 0o711
    assert stat.S_IMODE(root.stat().st_mode) == 0o711

    captured_popen_kwargs: list[dict] = []

    class FakeProc:
        pid = 99999
        returncode = 0

        def communicate(self, timeout=None):
            return "ok\n", ""

        def poll(self):
            return 0

    def fake_popen(cmd, **kwargs):
        captured_popen_kwargs.append(kwargs)
        return FakeProc()

    monkeypatch.setattr(executor_main.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(executor_main, "_terminate_process", lambda _p: True)

    with TestClient(app) as client:
        resp = client.post(
            "/execute",
            json={
                "language": "bash",
                "code": "echo hi",
                "workspace_path": "sess-alice",
                "tenant_uid": 24567,
            },
        )
        assert resp.status_code == 200

    # Workspace, results, and .scratch chowned to tenant_uid:1000 with SGID 0o2770
    assert (sess_dir, 24567, 1000) in chown_calls
    assert (sess_dir / "results", 24567, 1000) in chown_calls
    assert (sess_dir / ".scratch", 24567, 1000) in chown_calls
    assert stat.S_IMODE(sess_dir.stat().st_mode) == 0o2770
    assert stat.S_IMODE((sess_dir / "results").stat().st_mode) == 0o2770
    assert stat.S_IMODE((sess_dir / ".scratch").stat().st_mode) == 0o2770

    # Re-calling _ensure_workspace_dir on existing session must NOT downgrade 0o2770 back to 0o750
    _ensure_workspace_dir(root, "sess-alice")
    assert stat.S_IMODE(sess_dir.stat().st_mode) == 0o2770

    # Subprocess spawned as (tenant_uid, tenant_uid) with extra_groups=[] and umask=0o007
    assert len(captured_popen_kwargs) == 1
    kw = captured_popen_kwargs[0]
    assert kw["user"] == 24567
    assert kw["group"] == 24567
    assert kw["extra_groups"] == []
    assert kw["umask"] == 0o007


def test_prepare_workspace_rejects_cross_tenant_ownership_takeover(tmp_path, monkeypatch):
    """A workspace already owned by tenant A (20000..59999) must reject chown to tenant B with 403."""
    root = tmp_path / "workspace"
    root.mkdir()
    alice_ws = root / "sess-alice"
    alice_ws.mkdir()

    chown_calls: list[tuple[Path, int, int]] = []
    monkeypatch.setattr(executor_main, "_durable_execution_identity", lambda _s, _w: (1000, 1000))
    monkeypatch.setattr(executor_main.os, "chown", lambda p, u, g, **kw: chown_calls.append((Path(p), int(u), int(g))))

    real_stat = Path.stat

    class _FakeStat:
        def __init__(self, inner, st_uid: int):
            self._inner = inner
            self.st_uid = st_uid

        def __getattr__(self, name):
            return getattr(self._inner, name)

    def fake_stat(self, *args, **kwargs):
        st = real_stat(self, *args, **kwargs)
        if self == alice_ws:
            return _FakeStat(st, st_uid=20001)
        return st

    monkeypatch.setattr(Path, "stat", fake_stat)

    app = executor_main.create_app(
        workspace_root=str(root),
        state_root=str(tmp_path / "private"),
        envs_root=str(tmp_path / "envs"),
    )
    with TestClient(app) as client:
        resp = client.post(
            "/execute",
            json={
                "language": "bash",
                "code": "echo steal",
                "workspace_path": "sess-alice",
                "tenant_uid": 20002,
            },
        )
        assert resp.status_code == 403
        assert "different tenant" in resp.json()["detail"].lower()
        assert not any(p == alice_ws for p, _, _ in chown_calls)


@pytest.fixture
def tenant_retry(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir()
    session = ChatSession(
        id="sess-a",
        project_id="proj-a",
        owner_user_id="user-alice",
        workspace_path="users/user-alice/projects/proj-a/sessions/sess-a",
    )
    workspace = _ensure_workspace_dir(root, session.workspace_path)
    retry = prepare_retry_workspace(root, session, "run-new", [])
    retry.parent.chmod(0o750)
    payload = {
        "workspace_path": str(retry),
        "session_key": session.id,
        "run_id": "run-new",
        "tenant_uid": tenant_uid_for_user(session.owner_user_id),
        "language": "python",
        "code": "print(1)",
    }
    monkeypatch.setattr(executor_main, "_durable_execution_identity", lambda _s, _w: (1000, 1000))
    app = executor_main.create_app(
        workspace_root=str(root),
        state_root=str(tmp_path / "private"),
        envs_root=str(tmp_path / "envs"),
        min_free_disk_bytes=0,
    )
    # Simulate Fusion's uid:gid on an unprivileged test host, retaining real directory modes.
    owners = {path.stat().st_ino: (1000, 1000) for path in root.rglob("*")}
    real_fstat = os.fstat

    def fstat(fd):
        info = real_fstat(fd)
        if info.st_ino not in owners:
            return info
        fields = list(info)
        fields[stat.ST_UID], fields[stat.ST_GID] = owners[info.st_ino]
        return os.stat_result(fields)

    def fchown(fd, uid, gid):
        owners[real_fstat(fd).st_ino] = (uid, gid)

    def chown(path, uid, gid, **kwargs):
        owners[Path(path).stat().st_ino] = (uid, gid)

    monkeypatch.setattr(os, "fstat", fstat)
    monkeypatch.setattr(os, "fchown", fchown)
    monkeypatch.setattr(os, "chown", chown)
    with TestClient(app) as client:
        yield client, payload, workspace, retry, owners


@pytest.mark.parametrize("endpoint", ["/execute", "/execute/stream"])
def test_first_tenant_retry_prepares_only_session_scratch_and_attempt(tenant_retry, monkeypatch, endpoint):
    client, payload, workspace, retry, owners = tenant_retry
    expected = owners.copy()
    for directory in (workspace, retry.parent, retry):
        expected[directory.stat().st_ino] = (payload["tenant_uid"], 1000)

    def execute_steps(session_key, code, cwd, *_args, **kwargs):
        assert cwd == retry
        assert owners == expected
        for directory in (workspace, retry.parent, retry):
            assert stat.S_IMODE(directory.stat().st_mode) == 0o2770
        yield ("stdout", "ok\n")
        return executor_main.ExecuteResponse(
            language="python", profile_id="python-general", stdout="ok\n", stderr="", exit_code=0
        ).model_dump()

    monkeypatch.setattr(client.app.state.executor_sessions, "execute_steps", execute_steps)
    for _ in range(2):
        response = client.post(endpoint, json=payload)
        assert response.status_code == 200, response.text
        assert "ok" in response.text


@pytest.mark.parametrize("level", [0, 1, 2])
def test_tenant_retry_rejects_foreign_owner_before_any_change(tenant_retry, level):
    client, payload, workspace, retry, owners = tenant_retry
    directories = (workspace, retry.parent, retry)
    owners[directories[level].stat().st_ino] = (tenant_uid_for_user("user-bob"), 1000)
    before = owners.copy()
    response = client.post("/execute", json=payload)
    assert response.status_code == 403
    assert owners == before
    assert all(stat.S_IMODE(path.stat().st_mode) == 0o750 for path in directories)


@pytest.mark.parametrize("level", [0, 1, 2])
def test_tenant_retry_rejects_in_root_symlinks(tenant_retry, level):
    client, payload, workspace, retry, owners = tenant_retry
    directory = (workspace, retry.parent, retry)[level]
    target = directory.rename(directory.with_name("other"))
    directory.symlink_to(target, target_is_directory=True)
    before = owners.copy()
    assert client.post("/execute", json=payload).status_code == 400
    assert owners == before
    assert stat.S_IMODE(target.stat().st_mode) == 0o750


@pytest.mark.parametrize("case", ["tenant", "session", "run", "missing-run", "nested", "alias"])
def test_tenant_retry_requires_bound_workspace(tenant_retry, case):
    client, payload, workspace, retry, owners = tenant_retry
    if case == "tenant":
        payload["tenant_uid"] = tenant_uid_for_user("user-bob")
    elif case == "session":
        payload["session_key"] = "sess-other"
    elif case == "run":
        payload["run_id"] = "run-other"
    elif case == "missing-run":
        del payload["run_id"]
    elif case == "nested":
        nested = workspace / "unrelated" / workspace.name / ".scratch" / retry.name
        nested.mkdir(parents=True)
        payload["workspace_path"] = str(nested)
    else:
        payload["workspace_path"] = str(workspace / ".." / workspace.name / ".scratch" / retry.name)
    before = owners.copy()
    response = client.post("/execute/stream", json=payload)
    assert response.status_code == (403 if case == "tenant" else 400)
    assert owners == before


def test_env_manager_ensure_dir_chowns_before_chmod(tmp_path, monkeypatch):
    """chown must precede chmod so special permission bits are never cleared on Linux."""
    envs_root = tmp_path / "envs"
    manager = ProjectEnvManager(envs_root=envs_root, identity=(1000, 1000))
    order: list[str] = []
    monkeypatch.setattr(env_mod.os, "geteuid", lambda: 0)
    monkeypatch.setattr(env_mod.os, "chown", lambda *_a, **_kw: order.append("chown"))
    monkeypatch.setattr(env_mod.os, "chmod", lambda *_a, **_kw: order.append("chmod"))

    manager._ensure_dir(envs_root / "target", chown_to_identity=True, identity=(20001, 20001), mode=0o2750)
    assert order == ["chown", "chmod"]


def test_umask_0007_produces_group_readable_and_other_inaccessible_files(tmp_path):
    """Verify POSIX mode math: umask 0o007 -> files 0o660 (fusion-api gid=1000 reads, other tenants blocked)."""
    old_umask = os.umask(0o007)
    try:
        out_file = tmp_path / "artifact.tsv"
        out_file.write_text("gene\tlog2fc\nTP53\t2.1\n", encoding="utf-8")
        mode = stat.S_IMODE(out_file.stat().st_mode)
        assert mode == 0o660
        assert bool(mode & stat.S_IRGRP)  # fusion-api (gid=1000) can read/archive
        assert bool(mode & stat.S_IWGRP)
        assert not bool(mode & stat.S_IROTH)  # other tenant UIDs cannot read
        assert not bool(mode & stat.S_IWOTH)  # other tenant UIDs cannot write
        assert not bool(mode & stat.S_IXOTH)
    finally:
        os.umask(old_umask)


def test_python_worker_drops_privileges_with_umask_0007_and_proxy_gating(monkeypatch):
    calls: list[tuple] = []

    class FakeConn:
        def send(self, msg):
            calls.append(("send", msg))

        def recv(self):
            return {"type": "close"}

    monkeypatch.setattr(python_worker.os, "setsid", lambda: calls.append(("setsid",)))
    monkeypatch.setattr(python_worker.os, "setgroups", lambda g: calls.append(("setgroups", list(g))))
    monkeypatch.setattr(python_worker.os, "setgid", lambda gid: calls.append(("setgid", gid)))
    monkeypatch.setattr(python_worker.os, "setuid", lambda uid: calls.append(("setuid", uid)))
    monkeypatch.setattr(python_worker.os, "umask", lambda m: calls.append(("umask", m)))
    monkeypatch.setenv("BIOMNI_EGRESS_PROXY_URL", "http://egress-proxy:3128")
    monkeypatch.delenv("BIOMNI_EXECUTOR_ALLOW_SCIENCE_EGRESS", raising=False)
    monkeypatch.setenv("HTTP_PROXY", "http://egress-proxy:3128")
    monkeypatch.setenv("HTTPS_PROXY", "http://egress-proxy:3128")

    saved_env = dict(os.environ)
    try:
        python_worker._worker(FakeConn(), identity=(25000, 25000))
        assert ("setgroups", []) in calls
        assert ("setgid", 25000) in calls
        assert ("setuid", 25000) in calls
        assert ("umask", 0o007) in calls
        # Default: proxy env vars stripped from user worker
        assert "HTTP_PROXY" not in os.environ
        assert "HTTPS_PROXY" not in os.environ

        # Opt-in science egress: proxy env vars injected
        os.environ.clear()
        os.environ.update(saved_env)
        os.environ["BIOMNI_EXECUTOR_ALLOW_SCIENCE_EGRESS"] = "true"
        python_worker._worker(FakeConn(), identity=(25000, 25000))
        assert os.environ["HTTP_PROXY"] == "http://egress-proxy:3128"
        assert os.environ["HTTPS_PROXY"] == "http://egress-proxy:3128"
        assert "executor-r-base" in os.environ["NO_PROXY"]
    finally:
        os.environ.clear()
        os.environ.update(saved_env)


def test_env_manager_isolates_uv_cache_and_injects_proxy_with_umask_0027(tmp_path, monkeypatch):
    envs_root = tmp_path / "envs"
    manager = ProjectEnvManager(envs_root=envs_root, identity=(1000, 1000))

    assert manager.uv_cache_dir(20001) == envs_root / ".cache" / "uv-20001"
    assert manager.uv_cache_dir(20002) == envs_root / ".cache" / "uv-20002"
    assert manager.uv_cache_dir(None) == envs_root / ".cache" / "uv-1000"

    monkeypatch.setenv("BIOMNI_EGRESS_PROXY_URL", "http://egress-proxy:3128")
    monkeypatch.delenv("HTTP_PROXY", raising=False)
    monkeypatch.delenv("HTTPS_PROXY", raising=False)
    sub_env = manager._subprocess_env(home_dir=str(tmp_path), extra={"UV_CACHE_DIR": str(manager.uv_cache_dir(20001))})
    assert sub_env["HTTP_PROXY"] == "http://egress-proxy:3128"
    assert sub_env["HTTPS_PROXY"] == "http://egress-proxy:3128"
    assert sub_env["http_proxy"] == "http://egress-proxy:3128"
    assert sub_env["https_proxy"] == "http://egress-proxy:3128"
    assert "executor-r-base" in sub_env["NO_PROXY"]

    captured: list[dict] = []

    class FakeProc:
        pid = 12345
        returncode = 0

        def communicate(self, timeout=None):
            return "", ""

    monkeypatch.setattr(env_mod.os, "geteuid", lambda: 0)
    monkeypatch.setattr(env_mod.subprocess, "Popen", lambda cmd, **kw: captured.append(kw) or FakeProc())
    manager._run_subprocess(["echo", "ok"], env=sub_env, cwd=tmp_path, timeout_seconds=10, tenant_uid=21111)
    assert captured[0]["user"] == 21111
    assert captured[0]["group"] == 21111
    assert captured[0]["extra_groups"] == []
    assert captured[0]["umask"] == 0o027


def test_executor_r_base_forwarding_bypasses_http_proxy(monkeypatch):
    """All 5 internal executor -> executor-r-base urlopen paths must bypass HTTP_PROXY/HTTPS_PROXY."""

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            _ = self.rfile.read(length) if length else b""
            if self.path == "/execute":
                body = json.dumps(
                    {
                        "language": "r",
                        "profile_id": "r-base",
                        "stdout": "42\n",
                        "stderr": "",
                        "exit_code": 0,
                    }
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/execute/stream":
                body = b'event: execution_completed\ndata: {"type":"execution_completed","metadata":{"run_id":"r1","exit_code":0,"timed_out":false,"cancelled":false}}\n\n'
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(body)
            elif self.path.startswith("/runs/"):
                body = json.dumps(
                    {"run_id": "r1", "accepted": True, "terminated": True, "namespace_reset": False}
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
            elif self.path.endswith("/packages/stream"):
                body = b'event: install_completed\ndata: {"type":"install_completed","metadata":{"ok":true}}\n\n'
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(body)
            else:
                body = json.dumps({"ok": True, "env_id": "proj-1"}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        # Point proxies at a guaranteed dead port; direct opener with ProxyHandler({}) must still reach 127.0.0.1:port.
        monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
        monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:1")
        monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")
        monkeypatch.setenv("https_proxy", "http://127.0.0.1:1")
        monkeypatch.delenv("NO_PROXY", raising=False)
        monkeypatch.delenv("no_proxy", raising=False)

        base = f"http://127.0.0.1:{port}"
        req = executor_main.ExecuteRequest(
            language="r", code="cat(42)", workspace_path="/tmp", run_id="r1", tenant_uid=20001
        )

        # 1. _forward_execute
        res = executor_main._forward_execute(base, req, "r-base", lambda _rid: None)
        assert res.exit_code == 0 and res.stdout == "42\n"

        # 2. _forward_execute_stream
        chunks = list(executor_main._forward_execute_stream(base, req, "r-base", lambda _rid: None))
        assert any("execution_completed" in c for c in chunks)

        # 3. _forward_cancel
        cancel = executor_main._forward_cancel(base, "r1", fence=True)
        assert cancel["terminated"] is True

        # 4. _forward_env_request
        env_res = executor_main._forward_env_request(
            base,
            "/envs/proj-1/packages",
            method="POST",
            payload={"ecosystem": "r", "packages": ["jsonlite"]},
            timeout_seconds=10,
        )
        assert env_res["ok"] is True

        # 5. _stream_forward_env_install
        inst_chunks = list(
            executor_main._stream_forward_env_install(
                base,
                "/envs/proj-1/packages/stream",
                payload={"ecosystem": "r", "packages": ["jsonlite"]},
                timeout_seconds=10,
            )
        )
        assert any("install_completed" in c for c in inst_chunks)
    finally:
        server.shutdown()
        server.server_close()


def test_executor_client_passes_tenant_uid_on_all_execution_and_install_calls():
    sent: list[tuple[str, str, dict]] = []

    def transport(method, url, *, json=None, timeout=None):
        sent.append((method, url, dict(json or {})))
        return {"language": "python", "stdout": "", "stderr": "", "exit_code": 0, "ok": True}

    def stream_transport(method, url, *, json=None, timeout=None):
        sent.append((method, url, dict(json or {})))
        return iter([])

    client = ExecutorClient("http://exec:8010", transport=transport, stream_transport=stream_transport)
    client.execute(language="python", code="1", workspace_path="s", timeout_seconds=5, tenant_uid=22222)
    list(client.stream_execute(language="python", code="1", workspace_path="s", timeout_seconds=5, tenant_uid=22222))
    client.install_project_packages("p1", ecosystem="python", packages=["humanize"], tenant_uid=22222)
    list(client.stream_install_project_packages("p1", ecosystem="python", packages=["humanize"], tenant_uid=22222))

    assert len(sent) == 4
    assert all(payload.get("tenant_uid") == 22222 for _, _, payload in sent)


def test_compose_hardening_internal_executor_net_egress_proxy_and_capabilities():
    expected_executor_caps = {"SETUID", "SETGID", "CHOWN", "DAC_OVERRIDE", "FOWNER", "FSETID", "KILL"}
    for rel_path in ("docker-compose.yml", "deploy/compose.dev.yml"):
        raw = yaml.safe_load((REPO_ROOT / rel_path).read_text(encoding="utf-8"))
        networks = raw["networks"]
        assert networks["executor-net"].get("internal") is True, f"{rel_path}: executor-net must be internal: true"
        assert "egress-net" in networks, f"{rel_path}: missing egress-net"

        services = raw["services"]
        assert "egress-proxy" in services, f"{rel_path}: missing egress-proxy"
        proxy = services["egress-proxy"]
        assert set(proxy["networks"]) == {"executor-net", "egress-net"}
        assert proxy["cap_drop"] == ["ALL"]
        assert proxy["read_only"] is True
        assert proxy.get("tmpfs")
        assert "env_file" not in proxy
        assert proxy["environment"]["BIOMNI_EGRESS_ALLOWED_CIDRS"] == "${BIOMNI_EGRESS_ALLOWED_CIDRS:-}"
        for vol in proxy.get("volumes", []):
            vol_str = str(vol)
            assert "/app/workspace" not in vol_str
            assert "/app/db" not in vol_str
            assert "/app/data" not in vol_str

        for svc_name in ("executor", "executor-r-base"):
            svc = services[svc_name]
            assert svc["networks"] == ["executor-net"]
            assert svc["cap_drop"] == ["ALL"]
            assert set(svc["cap_add"]) == expected_executor_caps
            assert svc["read_only"] is True
            assert any("/tmp:" in entry and "noexec" not in entry for entry in svc["tmpfs"])
            assert svc["environment"]["BIOMNI_EGRESS_PROXY_URL"] == "http://egress-proxy:3128"
            assert (
                svc["environment"]["BIOMNI_EXECUTOR_ALLOW_SCIENCE_EGRESS"]
                == "${BIOMNI_EXECUTOR_ALLOW_SCIENCE_EGRESS:-false}"
            )

        for svc_name in ("fusion-api", "biomni-runtime"):
            svc = services[svc_name]
            assert svc["cap_drop"] == ["ALL"]
            assert "cap_add" not in svc
            assert svc["read_only"] is True
            assert any("/tmp:" in entry and "noexec" in entry and "nosuid" in entry for entry in svc["tmpfs"])


def test_normalize_workspace_shared_group_fixes_nested_dirs_files_and_skips_symlinks(tmp_path):
    """Real filesystem check: nested dirs, mkstemp 0o600 files, scripts, and symlink escape immunity."""
    uid = os.getuid()
    gid = os.getgid()

    outside = tmp_path / "outside"
    outside.mkdir()
    outside_secret = outside / "secret.txt"
    outside_secret.write_text("do-not-touch", encoding="utf-8")
    os.chmod(outside_secret, 0o600)
    outside_dir = outside / "dir"
    outside_dir.mkdir()
    os.chmod(outside_dir, 0o700)
    outside_nested = outside_dir / "inner.txt"
    outside_nested.write_text("still-private", encoding="utf-8")
    os.chmod(outside_nested, 0o600)

    ws = tmp_path / "workspace" / "sess-nested"
    ws.mkdir(parents=True)
    os.chmod(ws, 0o770)  # Missing SGID

    nested = ws / "results" / "sub" / "deep"
    nested.mkdir(parents=True)
    os.chmod(ws / "results", 0o700)
    os.chmod(ws / "results" / "sub", 0o700)
    os.chmod(nested, 0o755)  # World-readable/exec bits, missing SGID

    mkstemp_file = nested / "report.tsv"
    mkstemp_file.write_text("gene\tfc\nTP53\t2.5\n", encoding="utf-8")
    os.chmod(mkstemp_file, 0o600)

    world_file = ws / "results" / "world.txt"
    world_file.write_text("hello", encoding="utf-8")
    os.chmod(world_file, 0o644)

    script_file = ws / "results" / "run.sh"
    script_file.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
    os.chmod(script_file, 0o700)

    # Symlinks pointing outside workspace must NEVER be followed or modified
    (ws / "results" / "escape_file").symlink_to(outside_secret)
    (ws / "results" / "escape_dir").symlink_to(outside_dir)

    # .artifacts owned by shared_gid must be skipped
    artifacts_dir = ws / ".artifacts" / "run-1"
    artifacts_dir.mkdir(parents=True)
    frozen = artifacts_dir / "frozen.txt"
    frozen.write_text("archived", encoding="utf-8")
    os.chmod(frozen, 0o600)

    executor_main._normalize_workspace_shared_group(ws, tenant_uid=uid, shared_gid=gid)

    assert stat.S_IMODE(ws.stat().st_mode) == 0o2770
    assert stat.S_IMODE((ws / "results").stat().st_mode) == 0o2770
    assert stat.S_IMODE((ws / "results" / "sub").stat().st_mode) == 0o2770
    assert stat.S_IMODE(nested.stat().st_mode) == 0o2770
    assert stat.S_IMODE(mkstemp_file.stat().st_mode) == 0o660
    assert stat.S_IMODE(world_file.stat().st_mode) == 0o660
    assert stat.S_IMODE(script_file.stat().st_mode) == 0o770

    # External symlink targets are untouched
    assert stat.S_IMODE(outside_secret.stat().st_mode) == 0o600
    assert stat.S_IMODE(outside_dir.stat().st_mode) == 0o700
    assert stat.S_IMODE(outside_nested.stat().st_mode) == 0o600

    # .artifacts owned by shared_gid untouched
    assert stat.S_IMODE(frozen.stat().st_mode) == 0o600


def test_normalize_workspace_fchowns_before_fchmod_for_mismatched_gid_and_respects_uid_boundary(tmp_path, monkeypatch):
    """Files moved from /tmp with st_gid=tenant_uid get fchown(-1, 1000) before fchmod; foreign UIDs skipped."""
    ws = tmp_path / "sess-move"
    sub = ws / "results" / "moved_dir"
    sub.mkdir(parents=True)
    moved_file = sub / "from_tmp.txt"
    moved_file.write_text("data", encoding="utf-8")
    os.chmod(moved_file, 0o600)
    foreign_file = ws / "uploaded_by_fusion.csv"
    foreign_file.write_text("col\n1\n", encoding="utf-8")
    os.chmod(foreign_file, 0o640)

    moved_ino = moved_file.stat().st_ino
    sub_ino = sub.stat().st_ino
    foreign_ino = foreign_file.stat().st_ino

    real_lstat = os.lstat
    real_fstat = os.fstat

    class _FakeStat:
        def __init__(self, inner, *, st_uid: int, st_gid: int):
            self._inner = inner
            self.st_uid = st_uid
            self.st_gid = st_gid

        def __getattr__(self, name):
            return getattr(self._inner, name)

    def _wrap_stat(st):
        if st.st_ino == foreign_ino:
            return _FakeStat(st, st_uid=1000, st_gid=1000)
        return _FakeStat(st, st_uid=20001, st_gid=20001)

    monkeypatch.setattr(executor_main.os, "lstat", lambda p, **kw: _wrap_stat(real_lstat(p, **kw)))
    monkeypatch.setattr(executor_main.os, "fstat", lambda fd: _wrap_stat(real_fstat(fd)))

    ops: list[tuple[str, int, tuple]] = []

    def fake_fchown(fd, uid, gid):
        ops.append(("fchown", real_fstat(fd).st_ino, (uid, gid)))

    def fake_fchmod(fd, mode):
        ops.append(("fchmod", real_fstat(fd).st_ino, (mode,)))

    monkeypatch.setattr(executor_main.os, "fchown", fake_fchown)
    monkeypatch.setattr(executor_main.os, "fchmod", fake_fchmod)

    executor_main._normalize_workspace_shared_group(ws, tenant_uid=20001, shared_gid=1000)

    sub_ops = [op for op in ops if op[1] == sub_ino]
    assert sub_ops == [("fchown", sub_ino, (-1, 1000)), ("fchmod", sub_ino, (0o2770,))]

    file_ops = [op for op in ops if op[1] == moved_ino]
    assert file_ops == [("fchown", moved_ino, (-1, 1000)), ("fchmod", moved_ino, (0o660,))]

    # Foreign file owned by UID 1000 was NOT touched
    assert not any(op[1] == foreign_ino for op in ops)


def test_normalize_workspace_invoked_on_execute_and_before_stream_completion(tmp_path, monkeypatch):
    """Both /execute and /execute/stream (local & session) must normalize workspace before completion."""
    root = tmp_path / "workspace"
    root.mkdir()
    ws = root / "sess-norm"
    ws.mkdir()

    monkeypatch.setattr(executor_main, "_durable_execution_identity", lambda _s, _w: (1000, 1000))
    monkeypatch.setattr(executor_main.os, "chown", lambda *_a, **_kw: None)

    norm_calls: list[tuple[Path, int]] = []
    monkeypatch.setattr(
        executor_main,
        "_normalize_workspace_shared_group",
        lambda workspace, *, tenant_uid, **_kw: norm_calls.append((workspace, tenant_uid)),
    )

    class FakeProc:
        pid = 88888
        returncode = 0

        def __init__(self):
            import io

            self.stdout = io.StringIO("out\n")
            self.stderr = io.StringIO("")

        def communicate(self, timeout=None):
            return "out\n", ""

        def poll(self):
            return 0

        def wait(self, timeout=None):
            return 0

    monkeypatch.setattr(executor_main.subprocess, "Popen", lambda *_a, **_kw: FakeProc())
    monkeypatch.setattr(executor_main, "_terminate_process", lambda _p: True)

    app = executor_main.create_app(
        workspace_root=str(root),
        state_root=str(tmp_path / "private"),
        envs_root=str(tmp_path / "envs"),
    )

    # Stub session worker execution to avoid real setuid in unprivileged test process
    monkeypatch.setattr(
        app.state.executor_sessions,
        "execute",
        lambda *_a, **_kw: {
            "language": "python",
            "profile_id": "python-general",
            "stdout": "ok\n",
            "stderr": "",
            "exit_code": 0,
            "timed_out": False,
            "cancelled": False,
            "namespace_reset": False,
            "reset_reason": None,
            "stdout_truncated": False,
            "stderr_truncated": False,
        },
    )

    def fake_execute_steps(*_a, **_kw):
        yield ("stdout", "ok\n")
        return {
            "language": "python",
            "profile_id": "python-general",
            "stdout": "ok\n",
            "stderr": "",
            "exit_code": 0,
            "timed_out": False,
            "cancelled": False,
            "namespace_reset": False,
            "reset_reason": None,
            "stdout_truncated": False,
            "stderr_truncated": False,
        }

    monkeypatch.setattr(app.state.executor_sessions, "execute_steps", fake_execute_steps)

    with TestClient(app) as client:
        # 1. /execute local bash
        r1 = client.post(
            "/execute",
            json={"language": "bash", "code": "echo ok", "workspace_path": "sess-norm", "tenant_uid": 20001},
        )
        assert r1.status_code == 200
        assert norm_calls[-1] == (ws, 20001)

        # 2. /execute persistent python session
        r2 = client.post(
            "/execute",
            json={
                "language": "python",
                "code": "print(1)",
                "workspace_path": "sess-norm",
                "session_key": "s1",
                "tenant_uid": 20002,
            },
        )
        assert r2.status_code == 200
        assert norm_calls[-1] == (ws, 20002)

        # 3. /execute/stream local bash
        r3 = client.post(
            "/execute/stream",
            json={"language": "bash", "code": "echo ok", "workspace_path": "sess-norm", "tenant_uid": 20003},
        )
        assert r3.status_code == 200
        assert "execution_completed" in r3.text
        assert norm_calls[-1] == (ws, 20003)

        # 4. /execute/stream persistent python session
        r4 = client.post(
            "/execute/stream",
            json={
                "language": "python",
                "code": "print(1)",
                "workspace_path": "sess-norm",
                "session_key": "s1",
                "tenant_uid": 20004,
            },
        )
        assert r4.status_code == 200
        assert "execution_completed" in r4.text
        assert norm_calls[-1] == (ws, 20004)

        # Verify ordering invariant: normalization runs BEFORE execution_completed is yielded in SSE streams
        for mode in ("local", "session"):
            timeline: list[str] = []
            req = executor_main.ExecuteRequest(
                language="bash" if mode == "local" else "python",
                code="echo ok" if mode == "local" else "print(1)",
                workspace_path="sess-norm",
                session_key=None if mode == "local" else "s1",
                tenant_uid=20005,
            )
            stream = (
                executor_main._stream_local_execute(
                    local=app.state.executor_local,
                    request=req,
                    profile_id="bash-general",
                    workspace=ws,
                    command=["bash", "-lc", "echo ok"],
                    output_limit=10000,
                    on_after_execute=lambda tl=timeline: tl.append("normalized"),
                )
                if mode == "local"
                else executor_main._stream_session_execute(
                    sessions=app.state.executor_sessions,
                    check_admission=lambda _rid: None,
                    request=req,
                    profile_id="python-general",
                    workspace=ws,
                    output_limit=10000,
                    on_after_execute=lambda tl=timeline: tl.append("normalized"),
                )
            )
            for chunk in stream:
                if "event: execution_completed" in chunk:
                    timeline.append("completed")
            assert timeline == ["normalized", "completed"], (
                f"Expected normalized before completed for {mode}: {timeline}"
            )

    assert len(norm_calls) == 4


def test_r_base_403_cross_tenant_rejection_propagates_status_and_releases_lease(tmp_path, monkeypatch):
    """403/400 rejections from executor-r-base must NOT become 502 or leak execution concurrency leases."""
    import io
    from urllib import error as urllib_error

    root = tmp_path / "workspace"
    root.mkdir()
    ws = root / "sess-r"
    ws.mkdir()

    monkeypatch.setenv("BIOMNI_EXECUTOR_PROFILE_R_BASE_URL", "http://executor-r-base:8011")
    monkeypatch.setattr(executor_main.shutil, "which", lambda cmd: "/bin/bash" if cmd == "bash" else None)

    def fake_urlopen(req, **_kw):
        raise urllib_error.HTTPError(
            req.full_url,
            403,
            "Forbidden",
            {},
            io.BytesIO(b'{"detail":"Workspace is owned by a different tenant"}'),
        )

    monkeypatch.setattr(executor_main.urllib_request, "urlopen", fake_urlopen)

    app = executor_main.create_app(
        workspace_root=str(root),
        envs_root=str(tmp_path / "envs"),
        execution_concurrency=1,
        min_free_disk_bytes=0,
    )
    with TestClient(app) as client:
        # 1. /execute propagates 403 and releases its single concurrency slot
        r1 = client.post(
            "/execute",
            json={"language": "r", "code": "cat(1)", "workspace_path": "sess-r", "tenant_uid": 20002},
        )
        assert r1.status_code == 403
        assert "different tenant" in r1.json()["detail"].lower()
        assert app.state.executor_budget.active_count == 0

        # 2. /execute/stream surfaces 403 rejection event and releases its concurrency slot
        r2 = client.post(
            "/execute/stream",
            json={"language": "r", "code": "cat(1)", "workspace_path": "sess-r", "tenant_uid": 20002},
        )
        assert r2.status_code == 200
        assert "different tenant" in r2.text.lower()
        assert '"status_code": 403' in r2.text
        assert app.state.executor_budget.active_count == 0

        # 3. Subsequent local execution still acquires the slot cleanly (no lease leak)
        r3 = client.post(
            "/execute",
            json={"language": "bash", "code": "echo ok", "workspace_path": "sess-r", "tenant_uid": 20001},
        )
        assert r3.status_code == 200
        assert r3.json()["stdout"].strip() == "ok"
