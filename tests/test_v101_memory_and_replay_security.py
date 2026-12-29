from __future__ import annotations

from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from services.fusion_api.app.main import create_app
from tests.execution_events import execution_completed


class SecurityReplayRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-sec", "workspace_path": workspace_path}

    def stream_message(self, session_id, message, *, run_id, files=None):
        action = {"run_id": run_id, "action_id": "action-1"}
        yield AgentEvent(
            type="trace",
            session_id=session_id,
            content="Runtime provenance recorded.",
            metadata={"phase": "runtime_provenance", "provenance": {"env": "SECRET_ENV_VALUE"}},
        )
        yield AgentEvent(
            type="execution_started",
            session_id=session_id,
            run_id=run_id,
            content="print('RAW_EXEC_CODE_SECRET')",
            metadata={**action, "profile_id": "python-general", "workspace_path": "/internal/users/alice/ws"},
        )
        yield AgentEvent(
            type="execution_stdout",
            session_id=session_id,
            run_id=run_id,
            content="RAW_STDOUT_SECRET",
            metadata={**action, "workspace_path": "/internal/users/alice/ws"},
        )
        yield AgentEvent(
            type="execution_stderr",
            session_id=session_id,
            run_id=run_id,
            content="RAW_STDERR_SECRET",
            metadata=action,
        )
        yield execution_completed(
            session_id, run_id, action["action_id"], workspace_snapshot={"secret.txt": {"size_bytes": 1}}
        )
        yield AgentEvent(type="final_answer", session_id=session_id, content="safe answer")
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})


def _local_app(monkeypatch, tmp_path):
    monkeypatch.setenv("BIOMNI_AUTH_MODE", "local")
    monkeypatch.setenv("BIOMNI_ALLOW_REGISTER", "true")
    monkeypatch.setenv("BIOMNI_LOCAL_USERNAME", "admin")
    monkeypatch.setenv("BIOMNI_LOCAL_PASSWORD", "AdminPass123")
    return create_app(
        runtime_client_factory=lambda: SecurityReplayRuntimeClient(),
        storage_path=str(tmp_path / "fusion.db"),
        workspace_root=str(tmp_path / "ws"),
    )


def _register_and_login(app, username: str, display_name: str):
    client = TestClient(app)
    csrf = client.get("/api/v1/auth/csrf").json()["csrf_token"]
    resp = client.post(
        "/api/v1/auth/register",
        json={"username": username, "password": "Password123", "display_name": display_name},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 200
    return client, csrf, resp.json()["user"]


def test_memory_create_and_approve_enforce_ownership_and_server_identity(monkeypatch, tmp_path):
    app = _local_app(monkeypatch, tmp_path)
    alice, alice_csrf, alice_user = _register_and_login(app, "alice_user", "Dr. Alice")
    bob, bob_csrf, _bob_user = _register_and_login(app, "bob_user", "Dr. Bob")

    alice_proj = alice.post(
        "/api/v1/projects",
        json={"title": "Alice Study"},
        headers={"X-CSRF-Token": alice_csrf},
    ).json()["id"]

    # Bob cannot write memory into Alice's project
    idor_create = bob.post(
        f"/api/v1/projects/{alice_proj}/memories",
        json={"statement": "poison"},
        headers={"X-CSRF-Token": bob_csrf},
    )
    assert idor_create.status_code == 404

    # Client cannot forge scope, generalizable, or approved_by on creation
    forged = alice.post(
        f"/api/v1/projects/{alice_proj}/memories",
        json={
            "statement": "global poison",
            "scope": "global",
            "generalizable": True,
            "approved_by": "Fake PI",
        },
        headers={"X-CSRF-Token": alice_csrf},
    )
    assert forged.status_code == 422

    # Valid project memory stays project-scoped and unapproved
    created = alice.post(
        f"/api/v1/projects/{alice_proj}/memories",
        json={"statement": "TP53 mutated in cohort", "organism": "human", "assay": "bulk_rna_seq"},
        headers={"X-CSRF-Token": alice_csrf},
    )
    assert created.status_code == 200
    mem = created.json()["memory"]
    assert mem["scope"] == "project"
    assert mem["generalizable"] is False
    assert mem["approved_by"] is None
    mem_id = mem["memory_id"]

    # Bob cannot approve Alice's memory
    idor_approve = bob.post(
        f"/api/v1/memories/{mem_id}/approve",
        json={"generalizable": True},
        headers={"X-CSRF-Token": bob_csrf},
    )
    assert idor_approve.status_code == 404

    # Client cannot forge approver identity
    forged_approve = alice.post(
        f"/api/v1/memories/{mem_id}/approve",
        json={"approved_by": "Forged Name"},
        headers={"X-CSRF-Token": alice_csrf},
    )
    assert forged_approve.status_code == 422

    # Alice's approval binds her authenticated identity and keeps project scope
    approved = alice.post(
        f"/api/v1/memories/{mem_id}/approve",
        json={"generalizable": True},
        headers={"X-CSRF-Token": alice_csrf},
    )
    assert approved.status_code == 200
    approved_mem = approved.json()["memory"]
    assert approved_mem["approved_by"] == alice_user["display_name"]
    assert approved_mem["scope"] == "project"
    assert approved_mem["generalizable"] is True


def test_replay_sanitization_listing_and_revocation_with_csrf_and_ownership(monkeypatch, tmp_path):
    app = _local_app(monkeypatch, tmp_path)
    alice, alice_csrf, alice_user = _register_and_login(app, "alice_rep", "Alice")
    bob, bob_csrf, _bob_user = _register_and_login(app, "bob_rep", "Bob")

    sess_id = alice.post("/api/v1/sessions", json={}, headers={"X-CSRF-Token": alice_csrf}).json()["id"]
    msg = alice.post(
        f"/api/v1/sessions/{sess_id}/messages",
        json={"message": "run analysis"},
        headers={"X-CSRF-Token": alice_csrf},
    )
    assert msg.status_code == 200

    created = alice.post(
        f"/api/v1/sessions/{sess_id}/replay",
        headers={"X-CSRF-Token": alice_csrf},
    )
    assert created.status_code == 201
    share_id = created.json()["id"]

    # Projection and list endpoint report active replay
    listed = alice.get(f"/api/v1/sessions/{sess_id}/replays").json()["replays"]
    assert [r["id"] for r in listed] == [share_id]
    projection = alice.get(f"/api/v1/sessions/{sess_id}/projection").json()
    assert [r["id"] for r in projection["replays"]] == [share_id]

    # Public GET returns sanitized snapshot with zero internal secrets/paths/logs
    public_client = TestClient(app)
    replay_resp = public_client.get(f"/api/v1/replays/{share_id}")
    assert replay_resp.status_code == 200
    replay_json = replay_resp.json()
    raw_text = replay_resp.text
    assert "workspace_path" not in replay_json["session"]
    assert "owner_user_id" not in raw_text
    assert alice_user["id"] not in raw_text
    assert "SECRET_ENV_VALUE" not in raw_text
    assert "runtime_provenance" not in raw_text
    assert "RAW_EXEC_CODE_SECRET" not in raw_text
    assert "RAW_STDOUT_SECRET" not in raw_text
    assert "RAW_STDERR_SECRET" not in raw_text
    assert "workspace_snapshot" not in raw_text
    assert "metadata" not in replay_json["runs"][0]
    assert replay_json["messages"][1]["content"] == "safe answer"

    # Unauthenticated DELETE must fail with 401; missing CSRF fails with 403; Bob gets 404
    assert public_client.delete(f"/api/v1/replays/{share_id}").status_code == 401
    assert alice.delete(f"/api/v1/replays/{share_id}").status_code == 403
    assert bob.delete(f"/api/v1/replays/{share_id}", headers={"X-CSRF-Token": bob_csrf}).status_code == 404

    # Alice revokes her own replay -> both JSON and HTML view return 404
    revoked = alice.delete(f"/api/v1/replays/{share_id}", headers={"X-CSRF-Token": alice_csrf})
    assert revoked.status_code == 204
    assert public_client.get(f"/api/v1/replays/{share_id}").status_code == 404
    assert public_client.get(f"/replay/{share_id}/view").status_code == 404
    assert alice.get(f"/api/v1/sessions/{sess_id}/replays").json()["replays"] == []


def test_csrf_token_cache_uses_fifo_eviction_not_full_clear(monkeypatch, tmp_path):
    app = _local_app(monkeypatch, tmp_path)
    client = TestClient(app)

    first = client.get("/api/v1/auth/csrf").json()["csrf_token"]
    latest = first
    for _ in range(1005):
        latest = client.get("/api/v1/auth/csrf").json()["csrf_token"]

    assert first not in app.state.auth_csrf_tokens
    assert latest in app.state.auth_csrf_tokens
    assert len(app.state.auth_csrf_tokens) == 1000
