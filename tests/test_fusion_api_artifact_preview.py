from pathlib import Path

from biomni.agent.events import AgentEvent
from fastapi.testclient import TestClient
from services.fusion_api.app.main import create_app


class PreviewRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-preview", "workspace_path": workspace_path}

    def stream_message(self, session_id, message, *, files=None):
        yield AgentEvent(
            type="artifact_created",
            session_id=session_id,
            metadata={
                "name": "markers.csv",
                "path": "results/tables/markers.csv",
                "mime_type": "text/csv",
                "size_bytes": 32,
            },
        )
        yield AgentEvent(
            type="artifact_created",
            session_id=session_id,
            metadata={
                "name": "summary.txt",
                "path": "results/summary.txt",
                "mime_type": "text/plain",
                "size_bytes": 18,
            },
        )
        yield AgentEvent(
            type="artifact_created",
            session_id=session_id,
            metadata={
                "name": "analysis_report.md",
                "path": "results/analysis_report.md",
                "mime_type": "text/markdown",
                "size_bytes": 86,
            },
        )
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
        yield AgentEvent(type="final_answer", session_id=session_id, content="preview ready")
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})


def _client(workspace_root: Path):
    return TestClient(
        create_app(runtime_client_factory=lambda: PreviewRuntimeClient(), workspace_root=str(workspace_root))
    )


def _create_session_artifacts_and_files(client: TestClient, workspace_root: Path) -> list[dict]:
    workspace = workspace_root / "sess-preview"
    (workspace / "results/tables").mkdir(parents=True)
    (workspace / "results/figures").mkdir(parents=True)
    (workspace / "results/tables/markers.csv").write_text("gene,score\nA,1\nB,2\n", encoding="utf-8")
    (workspace / "results/summary.txt").write_text("Analysis complete.\n", encoding="utf-8")
    (workspace / "results/analysis_report.md").write_text(
        "## Analysis report\n\n**Top markers**\n\n| gene | score |\n|---|---:|\n| CD3D | 5.4 |\n",
        encoding="utf-8",
    )
    (workspace / "results/figures/plot.png").write_bytes(b"PNGDATA")

    client.post("/api/v1/sessions", json={"session_id": "sess-preview", "workspace_path": "sess-preview"})
    response = client.post("/api/v1/sessions/sess-preview/messages", json={"message": "create outputs"})
    assert response.status_code == 200
    return client.get("/api/v1/sessions/sess-preview/artifacts").json()["artifacts"]


def test_fusion_api_previews_csv_artifact_as_bounded_table(tmp_path):
    client = _client(tmp_path)
    artifacts = _create_session_artifacts_and_files(client, tmp_path)
    csv_artifact = next(artifact for artifact in artifacts if artifact["name"] == "markers.csv")

    response = client.get(f"/api/v1/sessions/sess-preview/artifacts/{csv_artifact['id']}/preview")

    assert response.status_code == 200
    assert response.json() == {
        "kind": "table",
        "name": "markers.csv",
        "columns": ["gene", "score"],
        "rows": [["A", "1"], ["B", "2"]],
        "truncated": False,
    }


def test_fusion_api_previews_text_artifact_with_bounded_content(tmp_path):
    client = _client(tmp_path)
    artifacts = _create_session_artifacts_and_files(client, tmp_path)
    text_artifact = next(artifact for artifact in artifacts if artifact["name"] == "summary.txt")

    response = client.get(f"/api/v1/sessions/sess-preview/artifacts/{text_artifact['id']}/preview")

    assert response.status_code == 200
    assert response.json() == {
        "kind": "text",
        "name": "summary.txt",
        "content": "Analysis complete.\n",
        "truncated": False,
    }


def test_fusion_api_previews_markdown_artifact_as_markdown_content(tmp_path):
    client = _client(tmp_path)
    artifacts = _create_session_artifacts_and_files(client, tmp_path)
    markdown_artifact = next(artifact for artifact in artifacts if artifact["name"] == "analysis_report.md")

    response = client.get(f"/api/v1/sessions/sess-preview/artifacts/{markdown_artifact['id']}/preview")

    assert response.status_code == 200
    assert response.json() == {
        "kind": "markdown",
        "name": "analysis_report.md",
        "content": "## Analysis report\n\n**Top markers**\n\n| gene | score |\n|---|---:|\n| CD3D | 5.4 |\n",
        "truncated": False,
    }


def test_fusion_api_previews_image_artifact_with_safe_content_url(tmp_path):
    client = _client(tmp_path)
    artifacts = _create_session_artifacts_and_files(client, tmp_path)
    image_artifact = next(artifact for artifact in artifacts if artifact["name"] == "plot.png")

    response = client.get(f"/api/v1/sessions/sess-preview/artifacts/{image_artifact['id']}/preview")

    assert response.status_code == 200
    assert response.json() == {
        "kind": "image",
        "name": "plot.png",
        "content_url": f"/api/v1/sessions/sess-preview/artifacts/{image_artifact['id']}/content",
    }


def test_fusion_api_artifact_preview_reuses_workspace_escape_protection(tmp_path):
    client = _client(tmp_path)
    artifacts = _create_session_artifacts_and_files(client, tmp_path)
    text_artifact = next(artifact for artifact in artifacts if artifact["name"] == "summary.txt")
    outside = tmp_path / "outside-secret.txt"
    outside.write_text("secret", encoding="utf-8")
    artifact_path = tmp_path / "sess-preview" / text_artifact["path"]
    artifact_path.unlink()
    artifact_path.symlink_to(outside)

    response = client.get(f"/api/v1/sessions/sess-preview/artifacts/{text_artifact['id']}/preview")

    assert response.status_code == 400
    assert response.json()["detail"] == "Unsafe artifact path"
