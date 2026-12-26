import hashlib

from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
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


def _client(workspace_root, db_path=None):
    kwargs = {"runtime_client_factory": lambda: TreeRuntimeClient()}
    if db_path is not None:
        kwargs["storage_path"] = str(db_path)
    kwargs["workspace_root"] = str(workspace_root)
    return TestClient(create_app(**kwargs))


def _create_and_run(client: TestClient, workspace_root) -> None:
    client.post("/api/v1/sessions", json={"session_id": "sess-tree", "workspace_path": "workspace/sess-tree"})
    workspace = workspace_root / "workspace/sess-tree"
    outputs = {
        "results/01_scrna_atlas/summary_dashboard.png": b"dashboard",
        "results/tables/markers.csv": b"gene,score\nA,1\n",
        "notebooks/analysis.ipynb": b'{"cells": []}',
    }
    for relative_path, content in outputs.items():
        path = workspace / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    response = client.post("/api/v1/sessions/sess-tree/messages", json={"message": "build outputs"})
    assert response.status_code == 200
    assert "summary_dashboard.png" in response.text


def _child(node, name):
    return next(child for child in node["children"] if child["name"] == name)


def _archived_path(source_path, content, run_id):
    digest = hashlib.sha256(content).hexdigest()
    return f".artifacts/{run_id}/{digest}/{source_path}"


def _node_at_path(tree, path):
    node = {"children": tree}
    for part in path.split("/"):
        node = _child(node, part)
    return node


def test_fusion_api_returns_hierarchical_artifact_tree_with_preview_kinds(tmp_path):
    client = _client(tmp_path)
    _create_and_run(client, tmp_path)

    response = client.get("/api/v1/sessions/sess-tree/artifacts/tree")

    assert response.status_code == 200
    tree = response.json()["tree"]
    assert [node["name"] for node in tree] == [".artifacts"]
    run_id = client.get("/api/v1/sessions/sess-tree/runs").json()["runs"][0]["id"]

    dashboard_path = _archived_path("results/01_scrna_atlas/summary_dashboard.png", b"dashboard", run_id)
    dashboard = _node_at_path(tree, dashboard_path)
    assert dashboard["type"] == "file"
    assert dashboard["path"] == dashboard_path
    assert dashboard["mime_type"] == "image/png"
    assert dashboard["preview_kind"] == "image"
    assert dashboard["sha256"] == hashlib.sha256(b"dashboard").hexdigest()

    markers = _node_at_path(tree, _archived_path("results/tables/markers.csv", b"gene,score\nA,1\n", run_id))
    assert markers["preview_kind"] == "table"

    notebook = _node_at_path(tree, _archived_path("notebooks/analysis.ipynb", b'{"cells": []}', run_id))
    assert notebook["preview_kind"] == "notebook"


def test_fusion_api_artifact_tree_persists_across_sqlite_app_restarts(tmp_path):
    db_path = tmp_path / "fusion.sqlite3"
    client = _client(tmp_path, db_path)
    _create_and_run(client, tmp_path)

    restarted = _client(tmp_path, db_path)
    tree = restarted.get("/api/v1/sessions/sess-tree/artifacts/tree").json()["tree"]

    run_id = restarted.get("/api/v1/sessions/sess-tree/runs").json()["runs"][0]["id"]
    markers_path = _archived_path("results/tables/markers.csv", b"gene,score\nA,1\n", run_id)
    assert _node_at_path(tree, markers_path)["path"] == markers_path


def test_fusion_api_replay_snapshot_includes_artifact_tree(tmp_path):
    client = _client(tmp_path)
    _create_and_run(client, tmp_path)
    created = client.post("/api/v1/sessions/sess-tree/replay").json()

    replay = client.get(f"/api/v1/replays/{created['id']}").json()

    run_id = replay["runs"][0]["id"]
    dashboard_path = _archived_path("results/01_scrna_atlas/summary_dashboard.png", b"dashboard", run_id)
    assert _node_at_path(replay["artifact_tree"], dashboard_path)["preview_kind"] == "image"


def test_fusion_api_artifact_tree_returns_empty_list_for_empty_session(tmp_path):
    client = _client(tmp_path)
    client.post("/api/v1/sessions", json={"session_id": "sess-empty", "workspace_path": "workspace/sess-empty"})

    response = client.get("/api/v1/sessions/sess-empty/artifacts/tree")

    assert response.status_code == 200
    assert response.json() == {"tree": []}


def test_artifact_tree_helper_handles_edge_case_paths():
    from services.fusion_api.app.artifact_helpers import _artifact_tree
    from services.fusion_api.app.main_models import StoredFile

    artifacts = [
        StoredFile(id="a1", name="empty", path="", mime_type="text/plain", size_bytes=0),
        StoredFile(
            id="a2", name="slash.csv", path="/results//slash.csv", mime_type="text/csv", size_bytes=12, sha256="abc"
        ),
        StoredFile(id="a3", name="collision", path="collision", mime_type="text/plain", size_bytes=4),
        StoredFile(id="a4", name="nested.txt", path="collision/nested.txt", mime_type="text/plain", size_bytes=5),
    ]

    tree = _artifact_tree(artifacts)

    names = [node["name"] for node in tree]
    assert names == ["collision", "results"]
    results = next(node for node in tree if node["name"] == "results")
    assert results["type"] == "directory"
    assert results["children"][0]["id"] == "a2"
    assert results["children"][0]["sha256"] == "abc"
