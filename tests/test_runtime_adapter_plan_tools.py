from biomni.agent.runtime_adapter import BiomniRuntimeAdapter


class FakeA1StructuredPlanEvents:
    def go_stream(self, prompt):  # pragma: no cover - structured stream should be preferred
        raise AssertionError("go_stream_events should be used")

    def go_stream_events(self, prompt):
        yield {
            "type": "todo_write",
            "metadata": {
                "payload": {
                    "mode": "create",
                    "steps": [
                        {"title": "Inspect matrix", "status": "completed"},
                        {"title": "Run model", "status": "pending"},
                    ],
                }
            },
        }
        yield {
            "type": "enter_plan_mode",
            "content": "Approve the model run before execution.",
            "metadata": {
                "approval_id": "approval-1",
                "plan_id": "plan-1",
                "steps": [{"id": "todo-2", "title": "Run model", "status": "pending"}],
            },
        }


class FakeA1TextPlanToolCalls:
    def go_stream(self, prompt):
        yield {
            "output": '<tool_call>{"name":"TodoWrite","arguments":{"mode":"create","steps":[{"title":"QC counts","status":"in_progress"}]}}</tool_call>'
        }
        yield {
            "output": '<tool_call>{"name":"EnterPlanMode","arguments":{"summary":"Review QC plan.","approval_id":"approval-text","plan_id":"plan-text","steps":[{"id":"todo-1","title":"QC counts","status":"in_progress"}]}}</tool_call>'
        }
        yield {"output": '<tool_call>{"name":"ExitPlanMode","arguments":{"approval_id":"approval-text"}}</tool_call>'}


def test_adapter_passes_structured_plan_tool_events_through_with_session_context():
    adapter = BiomniRuntimeAdapter(a1_factory=FakeA1StructuredPlanEvents, session_id="sess-1", run_id="run-1")

    events = list(adapter.stream_message("plan analysis"))

    assert [event.type for event in events] == ["trace", "trace", "todo_write", "enter_plan_mode", "done"]
    todo = events[2]
    assert todo.session_id == "sess-1"
    assert todo.run_id == "run-1"
    assert todo.metadata["payload"]["steps"][1]["title"] == "Run model"
    approval = events[3]
    assert approval.content == "Approve the model run before execution."
    assert approval.metadata["approval_id"] == "approval-1"
    assert approval.metadata["plan_id"] == "plan-1"


def test_adapter_maps_textual_plan_tool_calls_without_leaking_raw_payloads():
    adapter = BiomniRuntimeAdapter(a1_factory=FakeA1TextPlanToolCalls, session_id="sess-1", run_id="run-1")

    events = list(adapter.stream_message("plan analysis"))

    assert [event.type for event in events] == ["trace", "trace", "todo_write", "enter_plan_mode", "exit_plan_mode", "done"]
    assert events[2].metadata["payload"]["steps"][0]["title"] == "QC counts"
    assert events[3].content == "Review QC plan."
    assert events[3].metadata["approval_id"] == "approval-text"
    assert events[4].metadata == {"approval_id": "approval-text"}
    assert all("<tool_call>" not in (event.content or "") for event in events)
