from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import RunRecord, StoredFile, StoredMessage
from services.fusion_api.app.routers import session_tools

BASE = "/api/v1/sessions/source"


@pytest.fixture
def source(tmp_path):
    runtime = Mock()
    runtime.create_session.return_value = {"session_id": "source", "workspace_path": "source"}
    root = tmp_path / "ws"
    app = create_app(
        workspace_root=str(root), storage_path=str(tmp_path / "test.db"), runtime_client_factory=lambda: runtime
    )
    client = TestClient(app)
    assert client.post("/api/v1/sessions", json={"session_id": "source"}).status_code == 200
    runtime.reset_mock()
    storage = app.state.storage
    storage.create_run(RunRecord("original", "source", status="completed"))
    for role in ("user", "assistant"):
        storage.add_message("source", StoredMessage(role=role, content=role, run_id="original"))
    assert client.post(f"{BASE}/files/upload?filename=input.txt", content=b"input").status_code == 201
    return client, storage, root, runtime


def test_unsafe_path_aborts_clone(source):
    client, storage, root, runtime = source
    storage.add_file("source", StoredFile("invalid", "invalid", "../invalid", "text/plain", 1), kind="file")
    response = client.post(f"{BASE}/fork", json={"message_index": 0})
    assert response.status_code == 400
    assert [session.id for session in storage.list_sessions()] == ["source"]
    assert list(root.iterdir()) == [root / "source"]
    assert (root / "source/uploads/input.txt").read_bytes() == b"input"
    runtime.create_session.assert_not_called()


def test_source_disappears_at_open(source, monkeypatch):
    client, storage, root, runtime = source
    monkeypatch.setattr(session_tools, "copy_to_stage", Mock(side_effect=FileNotFoundError))
    response = client.post(f"{BASE}/fork", json={"message_index": 0})
    assert response.status_code == 409
    assert [session.id for session in storage.list_sessions()] == ["source"]
    assert list(root.iterdir()) == [root / "source"]
    runtime.create_session.assert_not_called()


def test_cleanup_error_preserves_original_conflict(source, monkeypatch, caplog):
    client, storage, root, runtime = source
    (root / "source/uploads/input.txt").write_bytes(b"changed")
    monkeypatch.setattr(session_tools.shutil, "rmtree", Mock(side_effect=PermissionError("cleanup denied")))
    response = client.post(f"{BASE}/duplicate")
    assert response.status_code == 409
    assert response.json()["detail"] == "Source file changed during clone"
    assert "cleanup denied" in caplog.text
    assert [session.id for session in storage.list_sessions()] == ["source"]
    runtime.create_session.assert_not_called()


@pytest.mark.parametrize("route", ["fork", "duplicate"])
def test_clone_history_and_files_are_independent(source, route):
    client, storage, root, runtime = source
    fork = route == "fork"
    if fork:
        storage.add_file("source", StoredFile("excluded", "excluded", "missing", "text/plain", 1), kind="artifact")
    response = client.post(f"{BASE}/{route}", json={"message_index": 0} if fork else {})
    assert response.status_code == 201
    clone = storage.get_session(response.json()["id"])
    original = storage.get_session("source")
    assert clone.parent_session_id == original.id
    assert clone.forked_from_message_index == (0 if fork else None)
    assert [message.run_id for message in original.messages] == ["original", "original"]
    history = original.messages[:1] if fork else original.messages
    assert clone.messages == [StoredMessage(m.role, m.content, m.created_at) for m in history]
    assert storage.list_runs(clone.id) == []
    assert clone.artifacts == []
    (copied,) = clone.files
    assert copied.id != original.files[0].id
    assert copied.sha256 == original.files[0].sha256
    assert (root / clone.workspace_path / copied.path).read_bytes() == b"input"
    runtime.create_session.assert_called_once_with(workspace_path=clone.workspace_path, session_id=clone.id)
