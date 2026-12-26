from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from services.fusion_api.app.main import create_app


def _fusion_compose_path() -> Path:
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "docker-compose.fusion.yml"
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("docker-compose.fusion.yml")


class FakeRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-env-db", "workspace_path": workspace_path}


def test_fusion_api_uses_db_path_from_environment(monkeypatch, tmp_path):
    db_path = tmp_path / "env-fusion.sqlite3"
    monkeypatch.setenv("BIOMNI_FUSION_DB_PATH", str(db_path))

    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))
    response = client.post("/api/v1/sessions", json={"session_id": "sess-env-db"})

    assert response.status_code == 200
    assert db_path.exists()


def test_fusion_api_requires_persistent_storage_without_explicit_memory_opt_in(monkeypatch):
    monkeypatch.delenv("BIOMNI_FUSION_DB_PATH", raising=False)
    monkeypatch.delenv("BIOMNI_ALLOW_MEMORY_STORAGE", raising=False)

    with pytest.raises(RuntimeError, match="BIOMNI_FUSION_DB_PATH"):
        create_app()


def test_fusion_compose_sets_fusion_db_path_for_shadow_service():
    compose = _fusion_compose_path().read_text()

    assert "BIOMNI_FUSION_DB_PATH: /app/workspace/fusion.sqlite3" in compose
