from biomni.agent.events import AgentEvent
from fastapi.testclient import TestClient
from services.fusion_api.app.main import create_app


class TreeRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-tree", "workspace_path": workspace_path}

    def stream_message(self, session_id, message, *, files=None):
        yield AgentEvent(
            type="artifact_created",
            session_id=session_id,
            metadata={
                "name": "summary_dashboard.png",
                "path": "results/01_scrna_atlas/summary_dashboard.png",
                "mime_type": "image/png",
                "size_bytes": 2048,
            },
        )
        yield AgentEvent(
            type="artifact_created",
            session_id=session_id,
            metadata={
                "name": "markers.csv",
                "path": "results/tables/markers.csv",
                "mime_type": "text/csv",
                "size_bytes": 512,
            },
        )
        yield AgentEvent(
            type="artifact_created",
            session_id=session_id,
            metadata={
                "name": "analysis.ipynb",
                "path": "notebooks/analysis.ipynb",
                "mime_type": "application/x-ipynb+json",
                "size_bytes": 4096,
            },
        )
        yield AgentEvent(type="final_answer", session_id=session_id, content="tree ready")
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})


def _client(db_path=None):
    kwargs = {"runtime_client_factory": lambda: TreeRuntimeClient()}
    if db_path is not None:
        kwargs["storage_path"] = str(db_path)
    return TestClient(create_app(**kwargs))


def _create_and_run(client: TestClient) -> None:
    client.post("/chat/sessions", json={"session_id": "sess-tree", "workspace_path": "workspace/sess-tree"})
    response = client.post("/chat/sessions/sess-tree/messages", json={"message": "build outputs"})
    assert response.status_code == 200
    assert "summary_dashboard.png" in response.text


def _child(node, name):
    return next(child for child in node["children"] if child["name"] == name)


def test_fusion_api_returns_hierarchical_artifact_tree_with_preview_kinds():
    client = _client()
    _create_and_run(client)

    response = client.get("/chat/sessions/sess-tree/artifacts/tree")

    assert response.status_code == 200
    tree = response.json()["tree"]
    assert [node["name"] for node in tree] == ["notebooks", "results"]

    results = _child({"children": tree}, "results")
    atlas = _child(results, "01_scrna_atlas")
    dashboard = _child(atlas, "summary_dashboard.png")
    assert dashboard["type"] == "file"
    assert dashboard["path"] == "results/01_scrna_atlas/summary_dashboard.png"
    assert dashboard["mime_type"] == "image/png"
    assert dashboard["preview_kind"] == "image"

    tables = _child(results, "tables")
    markers = _child(tables, "markers.csv")
    assert markers["preview_kind"] == "table"

    notebook = _child(_child({"children": tree}, "notebooks"), "analysis.ipynb")
    assert notebook["preview_kind"] == "notebook"


def test_fusion_api_artifact_tree_persists_across_sqlite_app_restarts(tmp_path):
    db_path = tmp_path / "fusion.sqlite3"
    client = _client(db_path)
    _create_and_run(client)

    restarted = _client(db_path)
    tree = restarted.get("/chat/sessions/sess-tree/artifacts/tree").json()["tree"]

    results = _child({"children": tree}, "results")
    assert _child(_child(results, "tables"), "markers.csv")["path"] == "results/tables/markers.csv"


def test_fusion_api_replay_snapshot_includes_artifact_tree():
    client = _client()
    _create_and_run(client)
    created = client.post("/chat/sessions/sess-tree/replay").json()

    replay = client.get(f"/replay/{created['id']}").json()

    results = _child({"children": replay["artifact_tree"]}, "results")
    assert _child(_child(results, "01_scrna_atlas"), "summary_dashboard.png")["preview_kind"] == "image"
