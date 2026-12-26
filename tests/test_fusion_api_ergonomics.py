"""Tests for session rename and file overwrite/delete endpoints."""

from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi.testclient import TestClient

from services.fusion_api.app.main import create_app

if TYPE_CHECKING:
    from pathlib import Path


class _StubRuntimeClient:
    def create_session(self, *, workspace_path: str, session_id: str | None = None) -> dict:
        return {"session_id": session_id or "sess-stub", "workspace_path": workspace_path}


def test_session_rename_endpoint(tmp_path: Path) -> None:
    app = create_app(
        runtime_client_factory=_StubRuntimeClient,
        storage_path=str(tmp_path / "fusion.db"),
        workspace_root=str(tmp_path / "workspace"),
    )
    client = TestClient(app)
    created = client.post("/api/v1/sessions", json={"session_id": "sess-rename"})
    assert created.status_code == 200

    renamed = client.patch("/api/v1/sessions/sess-rename", json={"title": "  RNA-seq 批次核对  "})
    assert renamed.status_code == 200
    assert renamed.json()["title"] == "RNA-seq 批次核对"

    fetched = client.get("/api/v1/sessions/sess-rename")
    assert fetched.status_code == 200
    assert fetched.json()["title"] == "RNA-seq 批次核对"

    blank = client.patch("/api/v1/sessions/sess-rename", json={"title": "   "})
    assert blank.status_code == 400


def test_file_upload_overwrite_and_delete(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    app = create_app(
        runtime_client_factory=_StubRuntimeClient,
        storage_path=str(tmp_path / "fusion.db"),
        workspace_root=str(workspace),
    )
    client = TestClient(app)
    assert client.post("/api/v1/sessions", json={"session_id": "sess-files"}).status_code == 200

    first = client.post(
        "/api/v1/sessions/sess-files/files/upload?filename=metadata.csv",
        content=b"sample,condition\ns1,ctrl\n",
        headers={"Content-Type": "text/csv"},
    )
    assert first.status_code == 201
    file_id = first.json()["id"]

    # Default upload without overwrite still rejects duplicate with 409
    dup = client.post(
        "/api/v1/sessions/sess-files/files/upload?filename=metadata.csv",
        content=b"sample,condition\ns1,treated\n",
        headers={"Content-Type": "text/csv"},
    )
    assert dup.status_code == 409

    # Upload with overwrite=true replaces content and updates size while preserving single file record
    replaced = client.post(
        "/api/v1/sessions/sess-files/files/upload?filename=metadata.csv&overwrite=true",
        content=b"sample,condition\ns1,treated\ns2,ctrl\n",
        headers={"Content-Type": "text/csv"},
    )
    assert replaced.status_code == 201
    assert replaced.json()["id"] == file_id
    assert replaced.json()["size_bytes"] == len(b"sample,condition\ns1,treated\ns2,ctrl\n")
    content_res = client.get(f"/api/v1/sessions/sess-files/files/{file_id}/content")
    assert content_res.status_code == 200
    assert b"s2,ctrl" in content_res.content

    # Delete removes both DB record and disk file
    deleted = client.delete(f"/api/v1/sessions/sess-files/files/{file_id}")
    assert deleted.status_code == 204
    listed = client.get("/api/v1/sessions/sess-files/files")
    assert listed.status_code == 200
    assert listed.json()["files"] == []
    assert not (workspace / "sess-files" / "uploads" / "metadata.csv").exists()
