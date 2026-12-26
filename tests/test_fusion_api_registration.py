from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from fastapi.testclient import TestClient

from services.fusion_api.app.main import create_app


class RegistrationRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id, "workspace_path": workspace_path}


def test_concurrent_registration_of_same_username_returns_conflict(monkeypatch, tmp_path):
    monkeypatch.setenv("BIOMNI_AUTH_MODE", "local")
    monkeypatch.setenv("BIOMNI_ALLOW_REGISTER", "true")
    app = create_app(
        runtime_client_factory=lambda: RegistrationRuntimeClient(),
        storage_path=str(tmp_path / "fusion.sqlite3"),
    )
    clients = [TestClient(app, raise_server_exceptions=False) for _ in range(2)]
    csrf_tokens = [client.get("/api/v1/auth/csrf").json()["csrf_token"] for client in clients]

    storage = app.state.fusion_storage
    original_lookup = storage.get_user_by_username
    lookup_barrier = Barrier(2)

    def synchronized_lookup(username: str):
        user = original_lookup(username)
        if username == "race-user" and user is None:
            lookup_barrier.wait(timeout=5)
        return user

    storage.get_user_by_username = synchronized_lookup

    def register(index: int):
        return clients[index].post(
            "/api/v1/auth/register",
            json={"username": "race-user", "password": "StrongPass1", "display_name": "Race User"},
            headers={"X-CSRF-Token": csrf_tokens[index]},
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(executor.map(register, range(2)))

    assert sorted(response.status_code for response in responses) == [200, 409]
    conflict = next(response for response in responses if response.status_code == 409)
    assert conflict.json()["detail"] == "Username already taken"
    assert conflict.json()["error"]["code"] == "conflict"
    with storage._connection_context() as conn:
        assert conn.execute("SELECT COUNT(*) FROM users WHERE username = 'race-user'").fetchone()[0] == 1
