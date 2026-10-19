import pytest
from fastapi.testclient import TestClient

from services.biomni_runtime.app.main import create_app as create_runtime_app
from services.executor.app.main import create_app as create_executor_app
from services.fusion_api.app.main import _render_replay_html, create_app as create_fusion_app
from services.fusion_api.app.main_models import ProjectRecord
from services.fusion_api.app.ui import FUSION_FAVICON_SVG, FUSION_UI_HTML


def test_service_metadata_uses_omics_assistant_product_brand(tmp_path):
    fusion = create_fusion_app(
        storage_path=str(tmp_path / "fusion.sqlite3"),
        workspace_root=str(tmp_path / "workspace"),
    )
    runtime = create_runtime_app()
    executor = create_executor_app(workspace_root=str(tmp_path / "executor"))

    assert fusion.title == "Omics Assistant API"
    assert runtime.title == "Omics Assistant Runtime"
    assert executor.title == "Omics Assistant Executor"

    assert TestClient(fusion).get("/health").json() == {"status": "ok", "service": "omics-assistant-api"}
    assert TestClient(runtime).get("/health").json() == {"status": "ok", "service": "omics-assistant-runtime"}
    with TestClient(executor) as client:
        assert client.get("/health").json() == {"status": "ok", "service": "omics-assistant-executor"}


def test_legacy_and_replay_surfaces_use_omics_assistant_product_brand(tmp_path):
    app = create_fusion_app(
        storage_path=str(tmp_path / "fusion.sqlite3"),
        workspace_root=str(tmp_path / "workspace"),
    )
    legacy_html = TestClient(app).get("/legacy").text
    replay_html = _render_replay_html({"session_id": "session-1"})

    for rendered in (legacy_html, replay_html, FUSION_FAVICON_SVG):
        assert "Omics Assistant" in rendered
        assert "组学助手" in rendered
        assert "Biomni" not in rendered

    assert "Omics Assistant" in FUSION_UI_HTML


def test_capability_service_labels_use_omics_assistant_product_brand(tmp_path):
    app = create_fusion_app(
        storage_path=str(tmp_path / "fusion.sqlite3"),
        workspace_root=str(tmp_path / "workspace"),
    )

    payload = TestClient(app).get("/chat/capabilities").json()

    assert payload["runtime"]["service"] == "omics-assistant-runtime"
    assert payload["executor"]["service"] == "omics-assistant-executor"


@pytest.mark.parametrize(
    ("stored_title", "display_title"),
    [
        ("Biomni Research", "Omics Assistant Research"),
        ("My research", "My research"),
        ("Biomni Research — donor effects", "Biomni Research — donor effects"),
    ],
)
def test_existing_default_project_title_is_presented_without_rewriting_storage(tmp_path, stored_title, display_title):
    app = create_fusion_app(
        storage_path=str(tmp_path / "fusion.sqlite3"),
        workspace_root=str(tmp_path / "workspace"),
    )
    storage = app.state.fusion_storage
    default_project = storage.ensure_default_project("user-local-dev")
    storage.update_project(default_project.id, title=stored_title)
    original = storage.get_project(default_project.id).to_dict()

    # Open the same database again to model an existing installation after upgrade.
    reopened = create_fusion_app(
        storage_path=str(tmp_path / "fusion.sqlite3"),
        workspace_root=str(tmp_path / "workspace"),
    )
    payload = TestClient(reopened).get("/chat/projects").json()

    assert payload["projects"][0]["id"] == default_project.id
    assert payload["projects"][0]["title"] == display_title
    assert reopened.state.storage.get_project(default_project.id).to_dict() == original


def test_user_created_project_with_retired_brand_title_is_not_rewritten(tmp_path):
    app = create_fusion_app(
        storage_path=str(tmp_path / "fusion.sqlite3"),
        workspace_root=str(tmp_path / "workspace"),
    )
    app.state.storage.save_project(ProjectRecord(id="project-custom", title="Biomni Research"))

    projects = TestClient(app).get("/chat/projects").json()["projects"]

    custom = next(project for project in projects if project["id"] == "project-custom")
    assert custom["title"] == "Biomni Research"
