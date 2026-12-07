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


def test_fusion_api_previews_html_pdf_notebook_and_code_artifacts_with_inline_pdf(tmp_path):
    workspace = tmp_path / "sess-p15"
    (workspace / "results").mkdir(parents=True)
    html_body = "<!doctype html><html><body><div id='plotly'>Chart</div><script>window.x=1;</script></body></html>"
    (workspace / "results/multiqc_report.html").write_text(html_body, encoding="utf-8")
    (workspace / "results/figure.pdf").write_bytes(b"%PDF-1.4\n%mock\n")
    nb_payload = (
        '{"nbformat": 4, "nbformat_minor": 5, "metadata": {"kernelspec": {"language": "python"}}, '
        '"cells": ['
        '{"cell_type": "markdown", "source": ["# QC Summary\\n", "All samples passed."]},'
        '{"cell_type": "code", "execution_count": 1, "source": ["import pandas as pd\\n", "print(42)"], '
        '"outputs": [{"output_type": "stream", "name": "stdout", "text": ["42\\n"]}]}'
        "]}"
    )
    (workspace / "results/analysis.ipynb").write_text(nb_payload, encoding="utf-8")
    (workspace / "results/bad.ipynb").write_text("{not valid json", encoding="utf-8")
    (workspace / "results/deseq2.R").write_text("library(DESeq2)\nprint('ok')\n", encoding="utf-8")
    (workspace / "results/run.py").write_text("import sys\nprint(sys.version)\n", encoding="utf-8")
    (workspace / "results/pipeline.sh").write_text("#!/usr/bin/env bash\necho ok\n", encoding="utf-8")
    (workspace / "results/params.yaml").write_text("reference: Control\npadj: 0.05\n", encoding="utf-8")
    (workspace / "results/metrics.json").write_text('{"deg_count": 12}\n', encoding="utf-8")

    class RichPreviewRuntimeClient:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id or "sess-p15", "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, files=None):
            specs = [
                ("multiqc_report.html", "results/multiqc_report.html", "text/html"),
                ("figure.pdf", "results/figure.pdf", "application/octet-stream"),
                ("analysis.ipynb", "results/analysis.ipynb", "application/x-ipynb+json"),
                ("bad.ipynb", "results/bad.ipynb", "application/x-ipynb+json"),
                ("deseq2.R", "results/deseq2.R", "application/octet-stream"),
                ("run.py", "results/run.py", "text/x-python"),
                ("pipeline.sh", "results/pipeline.sh", "application/octet-stream"),
                ("params.yaml", "results/params.yaml", "application/octet-stream"),
                ("metrics.json", "results/metrics.json", "application/json"),
            ]
            for name, rel_path, mime in specs:
                size = (workspace / rel_path).stat().st_size
                yield AgentEvent(
                    type="artifact_created",
                    session_id=session_id,
                    metadata={"name": name, "path": rel_path, "mime_type": mime, "size_bytes": size},
                )
            yield AgentEvent(type="final_answer", session_id=session_id, content="ready")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    client = TestClient(
        create_app(runtime_client_factory=lambda: RichPreviewRuntimeClient(), workspace_root=str(tmp_path))
    )
    client.post("/api/v1/sessions", json={"session_id": "sess-p15", "workspace_path": "sess-p15"})
    assert client.post("/api/v1/sessions/sess-p15/messages", json={"message": "emit"}).status_code == 200
    artifacts = {
        item["name"]: item for item in client.get("/api/v1/sessions/sess-p15/artifacts").json()["artifacts"]
    }

    # 1. HTML intercepted BEFORE plain text; includes content_url + html_content + content
    html_art = artifacts["multiqc_report.html"]
    html_preview = client.get(f"/api/v1/sessions/sess-p15/artifacts/{html_art['id']}/preview").json()
    assert html_preview["kind"] == "html"
    assert html_preview["content_url"] == f"/api/v1/sessions/sess-p15/artifacts/{html_art['id']}/content"
    assert html_preview["html_content"] == html_body
    assert html_preview["content"] == html_body
    assert html_preview["truncated"] is False
    # HTML download ALWAYS stays attachment even if inline=1 is requested (XSS defense-in-depth)
    html_content_resp = client.get(f"/api/v1/sessions/sess-p15/artifacts/{html_art['id']}/content?inline=1")
    assert html_content_resp.status_code == 200
    assert html_content_resp.headers["content-disposition"].startswith("attachment")

    # 2. PDF returns inline content_url + download_url; inline=1 serves inline application/pdf
    pdf_art = artifacts["figure.pdf"]
    pdf_preview = client.get(f"/api/v1/sessions/sess-p15/artifacts/{pdf_art['id']}/preview").json()
    assert pdf_preview == {
        "kind": "pdf",
        "name": "figure.pdf",
        "content_url": f"/api/v1/sessions/sess-p15/artifacts/{pdf_art['id']}/content?inline=1",
        "download_url": f"/api/v1/sessions/sess-p15/artifacts/{pdf_art['id']}/content",
    }
    pdf_inline = client.get(pdf_preview["content_url"])
    assert pdf_inline.status_code == 200
    assert pdf_inline.headers["content-type"].startswith("application/pdf")
    assert pdf_inline.headers["content-disposition"].startswith("inline")
    pdf_download = client.get(pdf_preview["download_url"])
    assert pdf_download.status_code == 200
    assert pdf_download.headers["content-disposition"].startswith("attachment")

    # 3. Valid notebook returns structured cells; malformed notebook falls back gracefully
    nb_art = artifacts["analysis.ipynb"]
    nb_preview = client.get(f"/api/v1/sessions/sess-p15/artifacts/{nb_art['id']}/preview").json()
    assert nb_preview["kind"] == "notebook"
    assert nb_preview["language"] == "python"
    assert nb_preview["nbformat"] == 4
    assert nb_preview["cell_count"] == 2
    assert nb_preview["truncated"] is False
    assert nb_preview["cells"][0]["cell_type"] == "markdown"
    assert "# QC Summary" in nb_preview["cells"][0]["source"]
    assert nb_preview["cells"][1]["cell_type"] == "code"
    assert nb_preview["cells"][1]["execution_count"] == 1
    assert nb_preview["cells"][1]["outputs"] == [{"output_type": "stream", "name": "stdout", "text": "42\n"}]

    bad_nb = artifacts["bad.ipynb"]
    bad_nb_preview = client.get(f"/api/v1/sessions/sess-p15/artifacts/{bad_nb['id']}/preview").json()
    assert bad_nb_preview["kind"] == "notebook"
    assert bad_nb_preview["cells"] == []
    assert "Invalid notebook JSON" in bad_nb_preview["parse_error"]

    # 4. Code files return kind="code" with language & extension
    expected_codes = [
        ("deseq2.R", "r", ".r"),
        ("run.py", "python", ".py"),
        ("pipeline.sh", "bash", ".sh"),
        ("params.yaml", "yaml", ".yaml"),
        ("metrics.json", "json", ".json"),
    ]
    for filename, expected_lang, expected_ext in expected_codes:
        art = artifacts[filename]
        preview = client.get(f"/api/v1/sessions/sess-p15/artifacts/{art['id']}/preview").json()
        assert preview["kind"] == "code"
        assert preview["language"] == expected_lang
        assert preview["extension"] == expected_ext
        assert preview["truncated"] is False
        assert len(preview["content"]) > 0
