from __future__ import annotations

import hashlib

from fastapi.testclient import TestClient

from services.fusion_api.app.auth import _hash_password
from services.fusion_api.app.main import create_app


class DurableAuthRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id, "workspace_path": workspace_path}


def _app(monkeypatch, db_path, *, password="correct horse battery staple"):
    monkeypatch.setenv("BIOMNI_AUTH_MODE", "local")
    monkeypatch.setenv("BIOMNI_LOCAL_USERNAME", "researcher")
    monkeypatch.setenv("BIOMNI_LOCAL_EMAIL", "researcher@example.org")
    monkeypatch.setenv("BIOMNI_LOCAL_PASSWORD", password)
    monkeypatch.setenv("BIOMNI_LOCAL_USER_ID", "user-researcher")
    return create_app(
        runtime_client_factory=lambda: DurableAuthRuntimeClient(),
        storage_path=str(db_path),
    )


def _csrf(client: TestClient) -> str:
    response = client.get("/api/v1/auth/csrf")
    assert response.status_code == 200
    return response.json()["csrf_token"]


def _login(client: TestClient, username: str, password: str) -> str:
    csrf = _csrf(client)
    response = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 200, response.text
    return csrf


def test_sqlite_auth_session_survives_application_restart(monkeypatch, tmp_path):
    db_path = tmp_path / "fusion.sqlite3"
    first = TestClient(_app(monkeypatch, db_path))
    _login(first, "researcher", "correct horse battery staple")
    raw_session_token = first.cookies.get("biomni_session")
    assert raw_session_token

    restarted = TestClient(_app(monkeypatch, db_path))
    restarted.cookies.set("biomni_session", raw_session_token)

    response = restarted.get("/api/v1/auth/me")
    assert response.status_code == 200
    assert response.json()["user"]["id"] == "user-researcher"


def test_sqlite_stores_only_hashes_of_session_and_csrf_tokens(monkeypatch, tmp_path):
    app = _app(monkeypatch, tmp_path / "fusion.sqlite3")
    client = TestClient(app)
    csrf = _login(client, "researcher", "correct horse battery staple")
    raw_session_token = client.cookies.get("biomni_session")
    assert raw_session_token

    with app.state.fusion_storage._connection_context() as conn:
        row = conn.execute("SELECT id, csrf_token_hash FROM user_sessions").fetchone()

    assert row is not None
    assert row["id"] == hashlib.sha256(raw_session_token.encode()).hexdigest()
    assert row["csrf_token_hash"] == hashlib.sha256(csrf.encode()).hexdigest()
    assert raw_session_token not in tuple(row)
    assert csrf not in tuple(row)


def test_logout_after_restart_durably_revokes_current_session(monkeypatch, tmp_path):
    db_path = tmp_path / "fusion.sqlite3"
    first = TestClient(_app(monkeypatch, db_path))
    _login(first, "researcher", "correct horse battery staple")
    raw_session_token = first.cookies.get("biomni_session")
    assert raw_session_token

    restarted = TestClient(_app(monkeypatch, db_path))
    restarted.cookies.set("biomni_session", raw_session_token)
    csrf = _csrf(restarted)
    logout = restarted.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    assert logout.status_code == 204

    third = TestClient(_app(monkeypatch, db_path))
    third.cookies.set("biomni_session", raw_session_token)
    assert third.get("/api/v1/auth/me").status_code == 401


def test_logout_all_revokes_only_current_users_sessions(monkeypatch, tmp_path):
    app = _app(monkeypatch, tmp_path / "fusion.sqlite3")
    storage = app.state.fusion_storage
    for user_id, username in (("user-alice", "alice"), ("user-bob", "bob")):
        storage.create_user(
            user_id=user_id,
            username=username,
            email=f"{username}@example.org",
            display_name=username.title(),
            password_hash=_hash_password("StrongPass1"),
        )

    alice_primary = TestClient(app)
    alice_other = TestClient(app)
    bob = TestClient(app)
    alice_csrf = _login(alice_primary, "alice", "StrongPass1")
    _login(alice_other, "alice", "StrongPass1")
    _login(bob, "bob", "StrongPass1")

    response = alice_primary.post("/api/v1/auth/logout-all", headers={"X-CSRF-Token": alice_csrf})
    assert response.status_code == 204
    assert alice_primary.get("/api/v1/auth/me").status_code == 401
    assert alice_other.get("/api/v1/auth/me").status_code == 401
    assert bob.get("/api/v1/auth/me").status_code == 200


def test_expired_sqlite_auth_session_is_rejected(monkeypatch, tmp_path):
    app = _app(monkeypatch, tmp_path / "fusion.sqlite3")
    client = TestClient(app)
    _login(client, "researcher", "correct horse battery staple")

    with app.state.fusion_storage._connection_context() as conn:
        conn.execute("UPDATE user_sessions SET expires_at = '2000-01-01T00:00:00+00:00'")

    assert client.get("/api/v1/auth/me").status_code == 401


def test_configured_local_password_rotation_uses_current_environment(monkeypatch, tmp_path):
    db_path = tmp_path / "fusion.sqlite3"
    first = TestClient(_app(monkeypatch, db_path))
    _login(first, "researcher", "correct horse battery staple")

    restarted = TestClient(_app(monkeypatch, db_path, password="new correct horse battery staple"))
    new_csrf = _csrf(restarted)
    accepted = restarted.post(
        "/api/v1/auth/login",
        json={"username": "researcher", "password": "new correct horse battery staple"},
        headers={"X-CSRF-Token": new_csrf},
    )

    old_password_client = TestClient(_app(monkeypatch, db_path, password="new correct horse battery staple"))
    old_csrf = _csrf(old_password_client)
    rejected = old_password_client.post(
        "/api/v1/auth/login",
        json={"username": "researcher", "password": "correct horse battery staple"},
        headers={"X-CSRF-Token": old_csrf},
    )

    assert accepted.status_code == 200
    assert rejected.status_code == 401


def test_new_login_prunes_expired_sqlite_sessions(monkeypatch, tmp_path):
    app = _app(monkeypatch, tmp_path / "fusion.sqlite3")
    client = TestClient(app)
    _login(client, "researcher", "correct horse battery staple")
    with app.state.fusion_storage._connection_context() as conn:
        conn.execute("UPDATE user_sessions SET expires_at = '2000-01-01T00:00:00+00:00'")

    _login(client, "researcher", "correct horse battery staple")

    with app.state.fusion_storage._connection_context() as conn:
        rows = conn.execute("SELECT expires_at FROM user_sessions").fetchall()
    assert len(rows) == 1
    assert rows[0]["expires_at"] > "2000-01-01T00:00:00+00:00"
