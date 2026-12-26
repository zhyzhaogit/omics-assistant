from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from services.fusion_api.app.main import create_app


class PlanRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-plan", "workspace_path": workspace_path}

    def stream_message(self, session_id, message, *, files=None):
        yield AgentEvent(
            type="plan_created",
            session_id=session_id,
            content="Plan created.",
            metadata={
                "steps": [
                    {"id": "step-qc", "title": "Check input quality"},
                    {"id": "step-atlas", "title": "Build scRNA atlas"},
                ]
            },
        )
        yield AgentEvent(type="plan_step_started", session_id=session_id, metadata={"step_id": "step-qc"})
        yield AgentEvent(type="plan_step_completed", session_id=session_id, metadata={"step_id": "step-qc"})
        yield AgentEvent(type="plan_step_started", session_id=session_id, metadata={"step_id": "step-atlas"})
        yield AgentEvent(
            type="plan_step_failed",
            session_id=session_id,
            content="Atlas build failed.",
            metadata={"step_id": "step-atlas", "error": "missing matrix"},
        )
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": False})


class SuccessfulTodoRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-todo-success", "workspace_path": workspace_path}

    def stream_message(self, session_id, message, *, files=None):
        yield AgentEvent(
            type="todo_write",
            session_id=session_id,
            metadata={
                "mode": "create",
                "steps": [
                    {"title": "解析任务", "status": "completed"},
                    {"title": "运行分析", "status": "completed"},
                    {"title": "输出结果", "status": "in_progress"},
                ],
            },
        )
        yield AgentEvent(type="final_answer", session_id=session_id, content="done")
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})


class IncrementalTodoRuntimeClient:
    def __init__(self):
        self.turn = 0

    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-todo-incremental", "workspace_path": workspace_path}

    def stream_message(self, session_id, message, *, files=None):
        self.turn += 1
        yield AgentEvent(
            type="todo_write",
            session_id=session_id,
            metadata={
                "mode": "create",
                "steps": [
                    {"title": f"第 {self.turn} 轮分析", "status": "in_progress"},
                    {"title": f"第 {self.turn} 轮报告", "status": "pending"},
                ],
            },
        )
        yield AgentEvent(
            type="todo_write",
            session_id=session_id,
            metadata={"mode": "update_step", "step_num": 1, "status": "completed"},
        )
        yield AgentEvent(type="final_answer", session_id=session_id, content=f"turn {self.turn} done")
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})


def _client(db_path=None):
    kwargs = {"runtime_client_factory": lambda: PlanRuntimeClient()}
    if db_path is not None:
        kwargs["storage_path"] = str(db_path)
    return TestClient(create_app(**kwargs))


def _client_with_runtime(runtime_client, db_path=None):
    kwargs = {"runtime_client_factory": lambda: runtime_client}
    if db_path is not None:
        kwargs["storage_path"] = str(db_path)
    return TestClient(create_app(**kwargs))


def _create_and_run(client: TestClient) -> None:
    client.post("/api/v1/sessions", json={"session_id": "sess-plan", "workspace_path": "workspace/sess-plan"})
    response = client.post("/api/v1/sessions/sess-plan/messages", json={"message": "analyze multiomics"})
    assert response.status_code == 200
    assert "event: plan_created" in response.text
    assert "event: plan_step_completed" in response.text
    assert "event: plan_step_failed" in response.text


def test_fusion_api_derives_plan_and_tasks_from_plan_events():
    client = _client()
    _create_and_run(client)

    plan = client.get("/api/v1/sessions/sess-plan/plan").json()
    tasks = client.get("/api/v1/sessions/sess-plan/tasks").json()

    assert [step["id"] for step in plan["steps"]] == ["step-qc", "step-atlas"]
    assert [step["title"] for step in plan["steps"]] == ["Check input quality", "Build scRNA atlas"]
    assert [step["status"] for step in plan["steps"]] == ["completed", "failed"]
    assert plan["steps"][1]["error"] == "missing matrix"
    assert tasks["tasks"] == plan["steps"]

    traces = client.get("/api/v1/sessions/sess-plan/traces").json()["traces"]
    assert [trace["type"] for trace in traces][:5] == [
        "plan_created",
        "plan_step_started",
        "plan_step_completed",
        "plan_step_started",
        "plan_step_failed",
    ]


def test_fusion_api_plan_persists_across_sqlite_app_restarts(tmp_path):
    db_path = tmp_path / "fusion.sqlite3"
    client = _client(db_path)
    _create_and_run(client)

    restarted = _client(db_path)
    plan = restarted.get("/api/v1/sessions/sess-plan/plan").json()

    assert [step["status"] for step in plan["steps"]] == ["completed", "failed"]
    assert plan["steps"][0]["completed_at"] is not None
    assert plan["steps"][1]["error"] == "missing matrix"


def test_fusion_api_replay_snapshot_includes_plan_steps():
    client = _client()
    _create_and_run(client)
    created = client.post("/api/v1/sessions/sess-plan/replay").json()

    replay = client.get(f"/api/v1/replays/{created['id']}").json()

    assert [step["id"] for step in replay["plan"]["steps"]] == ["step-qc", "step-atlas"]
    assert [step["status"] for step in replay["plan"]["steps"]] == ["completed", "failed"]


def test_fusion_api_empty_plan_for_session_without_plan_events():
    client = _client()
    client.post("/api/v1/sessions", json={"session_id": "sess-plan"})

    response = client.get("/api/v1/sessions/sess-plan/plan")

    assert response.status_code == 200
    assert response.json() == {"steps": []}


def test_fusion_api_archives_task_from_active_plan_and_tasks_but_keeps_traces_readable():
    client = _client()
    _create_and_run(client)

    response = client.delete("/api/v1/sessions/sess-plan/tasks/step-qc")

    assert response.status_code == 204
    assert response.content == b""
    plan = client.get("/api/v1/sessions/sess-plan/plan").json()
    tasks = client.get("/api/v1/sessions/sess-plan/tasks").json()
    assert [step["id"] for step in plan["steps"]] == ["step-atlas"]
    assert tasks["tasks"] == plan["steps"]
    traces = client.get("/api/v1/sessions/sess-plan/traces").json()["traces"]
    assert "plan_step_completed" in [trace["type"] for trace in traces]
    assert client.delete("/api/v1/sessions/sess-plan/tasks/step-qc").status_code == 404
    assert client.delete("/api/v1/sessions/sess-plan/tasks/missing").status_code == 404


def test_fusion_api_archived_task_stays_hidden_after_sqlite_restart(tmp_path):
    db_path = tmp_path / "fusion.sqlite3"
    client = _client(db_path)
    _create_and_run(client)
    assert client.delete("/api/v1/sessions/sess-plan/tasks/step-qc").status_code == 204

    restarted = _client(db_path)

    plan = restarted.get("/api/v1/sessions/sess-plan/plan").json()
    tasks = restarted.get("/api/v1/sessions/sess-plan/tasks").json()
    assert [step["id"] for step in plan["steps"]] == ["step-atlas"]
    assert tasks["tasks"] == plan["steps"]
    assert restarted.delete("/api/v1/sessions/sess-plan/tasks/step-qc").status_code == 404


def test_fusion_api_successful_done_terminalizes_running_todo_steps(tmp_path):
    db_path = tmp_path / "fusion.sqlite3"
    client = _client_with_runtime(SuccessfulTodoRuntimeClient(), db_path)
    client.post("/api/v1/sessions", json={"session_id": "sess-todo-success"})

    response = client.post("/api/v1/sessions/sess-todo-success/messages", json={"message": "run todo"})

    assert response.status_code == 200
    assert "event: done" in response.text
    plan = client.get("/api/v1/sessions/sess-todo-success/plan").json()
    assert [step["status"] for step in plan["steps"]] == ["completed", "completed", "completed"]

    restarted = _client_with_runtime(SuccessfulTodoRuntimeClient(), db_path)
    persisted_plan = restarted.get("/api/v1/sessions/sess-todo-success/plan").json()
    assert [step["status"] for step in persisted_plan["steps"]] == ["completed", "completed", "completed"]


def test_fusion_api_todo_writes_append_new_run_steps_without_overwriting_history(tmp_path):
    runtime = IncrementalTodoRuntimeClient()
    client = _client_with_runtime(runtime, tmp_path / "fusion.sqlite3")
    client.post("/api/v1/sessions", json={"session_id": "sess-todo-incremental"})

    assert (
        client.post("/api/v1/sessions/sess-todo-incremental/messages", json={"message": "first request"}).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v1/sessions/sess-todo-incremental/messages", json={"message": "follow-up request"}
        ).status_code
        == 200
    )

    steps = client.get("/api/v1/sessions/sess-todo-incremental/plan").json()["steps"]
    assert [step["title"] for step in steps] == [
        "第 1 轮分析",
        "第 1 轮报告",
        "第 2 轮分析",
        "第 2 轮报告",
    ]
    assert len({step["id"] for step in steps}) == 4
    assert [step["status"] for step in steps] == ["completed", "pending", "completed", "pending"]


def test_successful_followup_without_plan_does_not_complete_interrupted_prior_run(tmp_path):
    class InterruptedThenNoPlanRuntime:
        def __init__(self):
            self.turn = 0

        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id, "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, files=None):
            self.turn += 1
            if self.turn == 1:
                yield AgentEvent(
                    type="todo_write",
                    session_id=session_id,
                    metadata={
                        "mode": "create",
                        "steps": [
                            {"title": "Interrupted analysis", "status": "in_progress"},
                            {"title": "Not executed", "status": "pending"},
                        ],
                    },
                )
                yield AgentEvent(type="done", session_id=session_id, metadata={"ok": False})
            else:
                yield AgentEvent(type="final_answer", session_id=session_id, content="Answered without a new plan")
                yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    db_path = tmp_path / "fusion.sqlite3"
    client = _client_with_runtime(InterruptedThenNoPlanRuntime(), db_path)
    assert client.post("/api/v1/sessions", json={"session_id": "sess-history"}).status_code == 200
    assert client.post("/api/v1/sessions/sess-history/messages", json={"message": "analysis"}).status_code == 200
    before = client.get("/api/v1/sessions/sess-history/projection").json()["plan"]["steps"]
    assert [step["status"] for step in before] == ["in_progress", "pending"]

    assert client.post("/api/v1/sessions/sess-history/messages", json={"message": "short follow-up"}).status_code == 200

    restarted = _client_with_runtime(InterruptedThenNoPlanRuntime(), db_path)
    assert restarted.get("/api/v1/sessions/sess-history/projection").json()["plan"]["steps"] == before
