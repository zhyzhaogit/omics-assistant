import json

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from services.agent_runtime.app import main as runtime_main
from services.agent_runtime.app.native_agent import NativeAgentAdapter
from services.agent_runtime.app.native_agent.skills import SkillRegistry
from services.executor.app.main import create_app as create_executor_app
from services.fusion_api.app.main import create_app as create_fusion_app


class FakeLLMDifferentialExpressionWorkflow:
    def __init__(self):
        self.calls = 0

    def bind_tools(self, _tools):
        return self

    def stream(self, _messages):
        self.calls += 1
        code = "\n".join(
            [
                "import csv",
                "from pathlib import Path",
                "workspace = Path.cwd()",
                "input_path = workspace / 'uploads' / 'counts.csv'",
                "rows = list(csv.DictReader(input_path.open(encoding='utf-8')))",
                "genes = sorted({row['gene'] for row in rows})",
                "groups = sorted({row['group'] for row in rows})",
                "summary_lines = [f'groups={groups}', f'genes={len(genes)}']",
                "marker_rows = []",
                "for gene in genes:",
                "    tumor = [float(row['count']) for row in rows if row['gene'] == gene and row['group'] == 'tumor']",
                "    normal = [float(row['count']) for row in rows if row['gene'] == gene and row['group'] == 'normal']",
                "    tumor_mean = sum(tumor) / len(tumor)",
                "    normal_mean = sum(normal) / len(normal)",
                "    marker_rows.append({'gene': gene, 'tumor_mean': f'{tumor_mean:.2f}', 'normal_mean': f'{normal_mean:.2f}', 'delta': f'{tumor_mean - normal_mean:.2f}'})",
                "marker_rows.sort(key=lambda row: float(row['delta']), reverse=True)",
                "results = workspace / 'results'",
                "results.mkdir(exist_ok=True)",
                "with (results / 'markers.csv').open('w', newline='', encoding='utf-8') as handle:",
                "    writer = csv.DictWriter(handle, fieldnames=['gene', 'tumor_mean', 'normal_mean', 'delta'])",
                "    writer.writeheader()",
                "    writer.writerows(marker_rows)",
                "(results / 'summary.txt').write_text('\\n'.join(summary_lines), encoding='utf-8')",
                "print('top marker', marker_rows[0]['gene'], marker_rows[0]['delta'])",
            ]
        )
        if self.calls == 1:
            yield AIMessage(
                content="",
                tool_calls=[{"name": "execute_code", "args": {"code": code, "language": "python"}, "id": "call-de"}],
            )
        else:
            yield AIMessage(content="Synthetic differential expression workflow completed.")


class InProcessExecutorClient:
    def __init__(self, executor_client):
        self.executor_client = executor_client

    def execute(self, *, language, code, workspace_path, timeout_seconds):
        response = self.executor_client.post(
            "/execute",
            json={
                "language": language,
                "code": code,
                "workspace_path": workspace_path,
                "timeout_seconds": timeout_seconds,
            },
        )
        response.raise_for_status()
        from omics_assistant.agent.executor_client import ExecutionResult

        body = response.json()
        return ExecutionResult(
            language=body["language"],
            stdout=body["stdout"],
            stderr=body["stderr"],
            exit_code=body["exit_code"],
            timed_out=body["timed_out"],
            stdout_truncated=body.get("stdout_truncated", False),
            stderr_truncated=body.get("stderr_truncated", False),
        )


class InProcessRuntimeClient:
    def __init__(self, runtime_client):
        self.runtime_client = runtime_client

    def create_session(self, *, workspace_path=None, session_id=None):
        response = self.runtime_client.post(
            "/sessions",
            json={"session_id": session_id, "workspace_path": workspace_path},
        )
        response.raise_for_status()
        return response.json()

    def stream_message(self, session_id, message, *, files=None, run_id=None):
        assert run_id
        response = self.runtime_client.post(
            f"/sessions/{session_id}/messages/stream",
            json={"message": message, "files": files or [], "run_id": run_id},
        )
        response.raise_for_status()
        from omics_assistant.agent.events import AgentEvent

        for block in response.text.split("\n\n"):
            if not block.strip():
                continue
            data = "\n".join(line.removeprefix("data: ") for line in block.splitlines() if line.startswith("data: "))
            if not data:
                continue
            payload = json.loads(data)
            yield AgentEvent(
                type=payload["type"],
                session_id=payload.get("session_id"),
                run_id=payload.get("run_id"),
                content=payload.get("content"),
                metadata=payload.get("metadata") or {},
                timestamp=payload["timestamp"],
            )


def test_fusion_executes_synthetic_biomedical_workflow_from_uploaded_counts(monkeypatch, tmp_path):
    monkeypatch.setenv("BIOMNI_WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.setenv("BIOMNI_EXECUTOR_URL", "http://executor:8010")
    monkeypatch.setenv("BIOMNI_EXECUTOR_TIMEOUT_SECONDS", "10")
    executor_client = TestClient(create_executor_app(workspace_root=str(tmp_path)))
    empty_skills = SkillRegistry(know_how_dir=str(tmp_path / "no_skills"))

    def adapter_factory(*, session_id, run_id=None, workspace_path=None):
        return NativeAgentAdapter(
            session_id=session_id,
            run_id=run_id,
            workspace_path=workspace_path,
            llm_factory=FakeLLMDifferentialExpressionWorkflow,
            skill_registry=empty_skills,
            executor_client=InProcessExecutorClient(executor_client),
            executor_timeout_seconds=10,
        )

    runtime_client = TestClient(runtime_main.create_app(adapter_factory=adapter_factory))
    fusion_client = TestClient(
        create_fusion_app(
            runtime_client_factory=lambda: InProcessRuntimeClient(runtime_client), workspace_root=str(tmp_path)
        )
    )

    fusion_client.post("/api/v1/sessions", json={"session_id": "sess-bio-workflow"})
    counts_csv = "gene,sample,group,count\nEPCAM,S1,tumor,30\nEPCAM,S2,tumor,34\nEPCAM,S3,normal,5\nEPCAM,S4,normal,7\nPTPRC,S1,tumor,8\nPTPRC,S2,tumor,9\nPTPRC,S3,normal,15\nPTPRC,S4,normal,14\n"
    upload = fusion_client.post(
        "/api/v1/sessions/sess-bio-workflow/files/upload",
        params={"filename": "counts.csv"},
        content=counts_csv.encode("utf-8"),
        headers={"Content-Type": "text/csv"},
    )
    assert upload.status_code == 201

    stream = fusion_client.post(
        "/api/v1/sessions/sess-bio-workflow/messages",
        json={"message": "run synthetic differential expression", "files": ["uploads/counts.csv"]},
    )

    assert stream.status_code == 200
    assert stream.headers["X-Run-Id"] == fusion_client.app.state.storage.list_runs("sess-bio-workflow")[0].id
    assert "top marker EPCAM 26.00" in stream.text
    assert "Synthetic differential expression workflow completed." in stream.text
    artifacts = fusion_client.get("/api/v1/sessions/sess-bio-workflow/artifacts").json()["artifacts"]
    run_id = stream.headers["X-Run-Id"]
    output_paths = [artifact["path"] for artifact in artifacts]
    assert [path.rsplit("/", 1)[-1] for path in output_paths] == ["markers.csv", "summary.txt"]
    assert all(path.startswith(f".artifacts/{run_id}/") for path in output_paths)
    assert [artifact["path"] for artifact in artifacts] == output_paths
    markers = next(artifact for artifact in artifacts if artifact["name"] == "markers.csv")
    preview = fusion_client.get(f"/api/v1/sessions/sess-bio-workflow/artifacts/{markers['id']}/preview").json()
    assert preview["kind"] == "table"
    assert preview["columns"] == ["gene", "tumor_mean", "normal_mean", "delta"]
    assert preview["rows"][0] == ["EPCAM", "32.00", "6.00", "26.00"]

    replay_id = fusion_client.post("/api/v1/sessions/sess-bio-workflow/replay").json()["id"]
    replay = fusion_client.get(f"/api/v1/replays/{replay_id}").json()
    assert [artifact["path"] for artifact in replay["artifacts"]] == output_paths
