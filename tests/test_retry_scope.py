"""Exercise Fusion retries through the native model and executor boundaries."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from omics_assistant.agent.executor_client import ExecutionResult
from omics_assistant.agent.runtime_client import AgentRuntimeClient
from services.agent_runtime.app.main import create_app as create_runtime
from services.agent_runtime.app.native_agent import NativeAgentAdapter
from services.fusion_api.app.main import create_app

BASE = "/api/v1/sessions/scope"
LIST_UPLOADS = """
import json
import sys
from pathlib import Path

files = {p.name: p.read_text() for p in sorted(Path("uploads").glob("*")) if p.is_file()}
Path("inventory.json").write_text(json.dumps([sys.argv[1], files]))
print(json.dumps(files))
"""


@pytest.fixture
def executor(tmp_path):
    class LocalExecutor:
        def __init__(self):
            self.runs = {}

        def execute(self, *, language, code, workspace_path, run_id):
            cwd = Path(workspace_path).resolve()
            assert cwd.is_relative_to(tmp_path)
            assert language == "python" and code.strip() == LIST_UPLOADS.strip()
            result = subprocess.run(
                [sys.executable, "-I", "-c", LIST_UPLOADS, run_id],
                cwd=cwd,
                capture_output=True,
                text=True,
                timeout=5,
                check=True,
            )
            self.runs[run_id] = (cwd, json.loads(result.stdout))
            return ExecutionResult(language, result.stdout, result.stderr, result.returncode)

    return LocalExecutor()


@pytest.fixture
def conversation(tmp_path, executor):
    calls = []

    class Model:
        def bind_tools(self, tools):
            return self

        def stream(self, messages):
            calls.append(list(messages))
            if messages[-1].type == "human" and messages[-1].content == "list uploads":
                args = {"language": "python", "code": LIST_UPLOADS}
                call = {"name": "execute_code", "args": args, "id": f"inventory-{len(calls)}"}
                yield AIMessage(content="", tool_calls=[call])
                return
            yield AIMessage(content="Done.")

    def adapter_factory(*, workspace_path, **kwargs):
        return NativeAgentAdapter(
            **kwargs,
            workspace_path=str(tmp_path / workspace_path),
            llm_factory=Model,
            executor_client=executor,
            mcp_tools_builder=lambda **kwargs: ([], []),
        )

    with TestClient(create_runtime(adapter_factory=adapter_factory)) as runtime:

        def transport(method, url, *, json, stream):
            if url.endswith("/title"):
                return {"title": "Scope"}
            response = runtime.request(method, url, json=json)
            response.raise_for_status()
            return response.text if stream else response.json()

        app = create_app(
            runtime_client_factory=lambda: AgentRuntimeClient("http://testserver", transport=transport),
            workspace_root=str(tmp_path),
            storage_path=str(tmp_path / "scope.db"),
        )
        with TestClient(app) as client:
            assert client.post("/api/v1/sessions", json={"session_id": "scope"}).is_success
            yield client, calls


def _send(client, message, **options):
    response = client.post(f"{BASE}/messages", json={"message": message, **options})
    assert response.is_success, response.text
    run_id = response.headers["x-run-id"]
    run = client.app.state.storage.get_run("scope", run_id)
    assert run.status == "completed", run.error_summary or response.text[-2000:]
    return run_id


def _upload(client, name, content):
    response = client.post(f"{BASE}/files/upload?filename={name}", content=content)
    assert response.status_code == 201
    return response.json()


def _context(messages):
    return json.loads(messages[0].content.split("[Recorded Task Context]\n")[1].splitlines()[0])


def _check_inventory(client, run_id, files):
    expected = json.dumps([run_id, files], sort_keys=True).encode()
    digest = hashlib.sha256(expected).hexdigest()
    artifacts = client.get(f"{BASE}/artifacts").json()["artifacts"]
    inventories = [
        item for item in artifacts if item["name"] == "inventory.json" and run_id in Path(item["path"]).parts
    ]
    assert len(inventories) == 1, artifacts
    inventory = inventories[0]
    assert inventory["path"] == f".artifacts/{run_id}/{digest}/inventory.json"
    assert inventory["sha256"] == digest
    download = client.get(f"{BASE}/artifacts/{inventory['id']}/content")
    assert download.status_code == 200
    assert download.content == expected


@pytest.mark.parametrize("selected", [{}, {"source.csv": "original\n", "labels.csv": "A\n"}], ids=["empty", "attached"])
def test_retry_executor_sees_only_original_inputs_and_restores_session_cwd(conversation, executor, selected):
    client, _ = conversation
    initial = dict(selected)
    if selected:
        _upload(client, "unselected.csv", b"other")
        initial["unselected.csv"] = "other"
    paths = [_upload(client, name, data.encode())["path"] for name, data in selected.items()]
    source = _send(client, "list uploads", files=paths)
    session_cwd, visible = executor.runs[source]
    assert visible == initial
    _check_inventory(client, source, initial)
    storage = client.app.state.storage
    original = storage.get_run("scope", source).metadata["input_context"]["inputs"]
    assert [item["path"] for item in original] == paths
    _upload(client, "draft.csv", b"draft")

    workspaces = {session_cwd}
    retries = []
    for _ in range(2):
        source = _send(client, "list uploads", files=[], retry_run_id=source)
        retries.append(source)
        cwd, visible = executor.runs[source]
        assert visible == selected
        assert cwd not in workspaces
        workspaces.add(cwd)
        snapshot = storage.get_run("scope", source).metadata["input_context"]
        assert snapshot["inputs"] == original
        assert snapshot["available_inputs"] == original

    ordinary = _send(client, "list uploads")
    assert executor.runs[ordinary] == (session_cwd, {**initial, "draft.csv": "draft"})
    for run_id in retries:
        _check_inventory(client, run_id, selected)


def test_retry_without_inputs_excludes_later_draft_from_native_prompt(conversation):
    client, calls = conversation
    source = _send(client, "check")
    _upload(client, "draft.csv", b"draft")
    for _ in range(2):
        source = _send(client, "check", files=[], retry_run_id=source)
        assert _context(calls[-1])["inputs"] == []
        assert "draft.csv" not in calls[-1][0].content
        assert [m.content for m in calls[-1][1:]] == ["check"]

    _send(client, "ordinary")
    assert "- uploads/draft.csv" in calls[-1][0].content
    assert "Use the recorded `inputs`" in calls[-1][0].content
    assert _context(calls[-1])["inputs"] == []


def test_archived_input_follows_the_selected_run_through_followup_and_retry(conversation, executor, monkeypatch):
    client, calls = conversation
    first = _send(client, "list uploads")
    _upload(client, "other.csv", b"newer")
    _send(client, "list uploads")
    artifacts = client.get(f"{BASE}/artifacts").json()["artifacts"]
    selected = next(item for item in artifacts if first in item["path"])
    path = selected["path"]
    root = executor.runs[first][0]
    original = (root / path).read_bytes()
    assert len(artifacts) == 2 and (root / "inventory.json").read_bytes() != original

    source = _send(client, "list uploads", files=[path])
    storage = client.app.state.storage
    snapshot = storage.get_run("scope", source).metadata["input_context"]
    assert [item["id"] for item in snapshot["inputs"]] == [selected["id"]]
    assert snapshot["inputs"][0]["sha256"] == hashlib.sha256(original).hexdigest()
    assert snapshot["manifest"]["file_hashes"] == {path: selected["sha256"]}
    hashes = storage.get_run("scope", source).metadata["governance"]["manifest"]["file_hashes"]
    assert hashes[path] == selected["sha256"]
    assert hashes["inventory.json"] == hashlib.sha256((root / "inventory.json").read_bytes()).hexdigest()
    assert hashes["inventory.json"] != hashes[path]
    _send(client, "follow up")
    assert _context(calls[-1])["inputs"] == snapshot["inputs"]

    execute = executor.execute

    def inspect_retry(*, workspace_path, language, code, run_id):
        workspace = Path(workspace_path)
        assert workspace != root
        assert [p.relative_to(workspace).as_posix() for p in workspace.rglob("*") if p.is_file()] == [path]
        assert (workspace / path).read_bytes() == original
        return execute(workspace_path=workspace_path, language=language, code=code, run_id=run_id)

    monkeypatch.setattr(executor, "execute", inspect_retry)
    retry = _send(client, "list uploads", retry_run_id=source)
    assert retry in executor.runs
    assert storage.get_run("scope", retry).metadata["input_context"]["inputs"] == snapshot["inputs"]
    assert storage.get_run("scope", retry).metadata["governance"]["manifest"]["file_hashes"][path] == selected["sha256"]
    assert (root / path).read_bytes() == original
    assert not executor.runs[retry][0].exists()

    # Even a registered archive is unusable if the bytes no longer match the selected version.
    (root / path).write_bytes(b"changed")
    for options in ({"files": [path]}, {"retry_run_id": source}):
        response = client.post(f"{BASE}/messages", json={"message": "list uploads", **options})
        assert response.status_code == 409
    foreign = client.post("/api/v1/sessions", json={"session_id": "other"}).json()["id"]
    response = client.post(f"/api/v1/sessions/{foreign}/messages", json={"message": "check", "files": [path]})
    assert response.status_code == 422


def test_native_retry_uses_original_design_inputs_and_history_after_new_design(conversation):
    client, calls = conversation
    _send(client, "prefix")
    matrix = _upload(client, "matrix.csv", b"feature,a,b,c,d\nf1,1,2,3,4\n")
    metadata = _upload(client, "labels.csv", b"sample,group\na,A\nb,A\nc,B\nd,B\n")
    files = [matrix["path"], metadata["path"]]
    design = {
        "modality": "proteomics",
        "matrix_file_id": matrix["id"],
        "metadata_file_id": metadata["id"],
        "condition_col": "group",
        "contrast": ["B", "A"],
    }
    source = _send(client, "check", files=files, design_context=design)
    original = _context(calls[-1])
    assert original["confirmed_design"]["contrast"] == ["B", "A"]
    _send(client, "later", files=files, design_context={**design, "contrast": ["A", "B"]})
    assert _context(calls[-1])["confirmed_design"]["contrast"] == ["A", "B"]
    _upload(client, "draft.csv", b"draft")

    _send(client, "check", files=[], retry_run_id=source)
    retry = _context(calls[-1])
    assert retry["confirmed_design"] == original["confirmed_design"]
    assert retry["inputs"] == original["inputs"]
    assert [item["path"] for item in retry["inputs"]] == files
    prompt = calls[-1][0].content
    assert all(f"- {path}" in prompt for path in files)
    assert "draft.csv" not in prompt
    assert [(m.type, m.content) for m in calls[-1][1:]] == [("human", "prefix"), ("ai", "Done."), ("human", "check")]


def test_compacted_prefix_rejects_retry_before_model_call(conversation):
    client, calls = conversation
    _send(client, "prefix")
    source = _send(client, "check")
    assert client.post(f"{BASE}/compact", json={"keep_recent_messages": 2}).is_success
    messages = client.get(f"{BASE}/projection").json()["messages"]
    assert messages[-2]["run_id"] == source and not messages[-2].get("can_retry")
    response = client.post(f"{BASE}/messages", json={"message": "check", "retry_run_id": source})
    assert response.status_code == 409
    assert "compacted" in response.json()["detail"]
    assert len(calls) == 2
    fresh = _send(client, "fresh")
    retried = _send(client, "fresh", files=[], retry_run_id=fresh)
    messages = client.get(f"{BASE}/projection").json()["messages"]
    assert [m["run_id"] for m in messages if m.get("can_retry")] == [fresh, retried]


def test_projected_retry_digests_match_existing_conversation_format():
    from services.fusion_api.app.main_models import StoredMessage
    from services.fusion_api.app.run_context import history_digests

    messages = [
        StoredMessage(role="user", content='查看 "group"\n数据'),
        StoredMessage(role="assistant", content="Two groups — A, B."),
        StoredMessage(role="user", content="继续"),
    ]
    expected = [
        hashlib.sha256(json.dumps([(m.role, m.content) for m in messages[:i]], ensure_ascii=False).encode()).hexdigest()
        for i in range(len(messages) + 1)
    ]
    assert history_digests(messages) == expected
