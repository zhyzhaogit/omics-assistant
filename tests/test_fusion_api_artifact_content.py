from pathlib import Path

from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from services.fusion_api.app.main import create_app


class ContentRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-content", "workspace_path": workspace_path}

    def stream_message(self, session_id, message, *, files=None):
        yield AgentEvent(
            type="artifact_created",
            session_id=session_id,
            metadata={
                "name": "plot.png",
                "path": "results/figures/plot.png",
                "mime_type": "image/png",
                "size_bytes": 7,
            },
        )
        yield AgentEvent(
            type="artifact_created",
            session_id=session_id,
            metadata={
                "name": "markers.csv",
                "path": "results/tables/markers.csv",
                "mime_type": "text/csv",
                "size_bytes": 18,
            },
        )
        yield AgentEvent(type="final_answer", session_id=session_id, content="content ready")
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})


def _client(workspace_root: Path):
    return TestClient(
        create_app(runtime_client_factory=lambda: ContentRuntimeClient(), workspace_root=str(workspace_root))
    )


def _create_session_artifacts_and_files(client: TestClient, workspace_root: Path) -> list[dict]:
    workspace = workspace_root / "sess-content"
    (workspace / "results/figures").mkdir(parents=True)
    (workspace / "results/tables").mkdir(parents=True)
    (workspace / "results/figures/plot.png").write_bytes(b"PNGDATA")
    (workspace / "results/tables/markers.csv").write_text("gene,score\nA,1\n", encoding="utf-8")

    client.post("/api/v1/sessions", json={"session_id": "sess-content", "workspace_path": "sess-content"})
    response = client.post("/api/v1/sessions/sess-content/messages", json={"message": "create outputs"})
    assert response.status_code == 200
    return client.get("/api/v1/sessions/sess-content/artifacts").json()["artifacts"]


def test_fusion_api_serves_artifact_content_from_session_workspace(tmp_path):
    client = _client(tmp_path)
    artifacts = _create_session_artifacts_and_files(client, tmp_path)
    plot = next(artifact for artifact in artifacts if artifact["name"] == "plot.png")

    response = client.get(f"/api/v1/sessions/sess-content/artifacts/{plot['id']}/content")

    assert response.status_code == 200
    assert response.content == b"PNGDATA"
    assert response.headers["content-type"] == "image/png"
    assert 'filename="plot.png"' in response.headers["content-disposition"]


def test_fusion_api_serves_text_artifact_with_declared_mime_type(tmp_path):
    client = _client(tmp_path)
    artifacts = _create_session_artifacts_and_files(client, tmp_path)
    csv = next(artifact for artifact in artifacts if artifact["name"] == "markers.csv")

    response = client.get(f"/api/v1/sessions/sess-content/artifacts/{csv['id']}/content")

    assert response.status_code == 200
    assert response.text == "gene,score\nA,1\n"
    assert response.headers["content-type"].startswith("text/csv")


def test_fusion_api_artifact_content_rejects_symlink_escape(tmp_path):
    client = _client(tmp_path)
    artifacts = _create_session_artifacts_and_files(client, tmp_path)
    plot = next(artifact for artifact in artifacts if artifact["name"] == "plot.png")
    outside = tmp_path / "outside-secret.txt"
    outside.write_text("secret", encoding="utf-8")
    artifact_path = tmp_path / "sess-content" / plot["path"]
    artifact_path.unlink()
    artifact_path.symlink_to(outside)

    response = client.get(f"/api/v1/sessions/sess-content/artifacts/{plot['id']}/content")

    assert response.status_code == 400
    assert response.json()["detail"] == "Unsafe artifact path"


def test_fusion_api_artifact_content_returns_404_for_missing_artifact_or_file(tmp_path):
    client = _client(tmp_path)
    artifacts = _create_session_artifacts_and_files(client, tmp_path)
    plot = next(artifact for artifact in artifacts if artifact["name"] == "plot.png")
    (tmp_path / "sess-content" / plot["path"]).unlink()

    missing_file = client.get(f"/api/v1/sessions/sess-content/artifacts/{plot['id']}/content")
    missing_artifact = client.get("/api/v1/sessions/sess-content/artifacts/artifact-missing/content")

    assert missing_file.status_code == 404
    assert missing_file.json()["detail"] == "Artifact file not found"
    assert missing_artifact.status_code == 404
    assert missing_artifact.json()["detail"] == "Artifact not found"
