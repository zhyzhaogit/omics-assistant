from biomni.agent.runtime_adapter import BiomniRuntimeAdapter

_MALFORMED_FINAL_UPDATES = (
    '<tool_call>{"name":"TodoWrite","arguments":{"mode":"update_step",'
    '"step_num":1,"status":"completed"}}<tool_call>'
    '{"name":"TodoWrite","arguments":{"mode":"update_step",'
    '"step_num":2,"status":"completed"}}<tool_call>'
    '{"name":"TodoWrite","arguments":{"mode":"update_step",'
    '"step_num":3,"status":"completed"}}<tool_call>'
    '{"name":"TodoWrite","arguments":{"mode":"update_step",'
    '"step_num":4,"status":"completed"}}'
)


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


class FakeA1ExplicitFinalPlanUpdates:
    def go_stream(self, prompt):
        yield {
            "output": (
                '<tool_call>{"name":"TodoWrite","arguments":{"mode":"create","steps":['
                '{"title":"Inspect","status":"in_progress"},'
                '{"title":"Report","status":"pending"}]}}</tool_call>'
                '<execute>print("observed")</execute>'
            )
        }
        yield {
            "output": (
                '<tool_call>{"name":"TodoWrite","arguments":{"mode":"update_step",'
                '"step_num":1,"status":"completed"}}</tool_call>'
                '<tool_call>{"name":"TodoWrite","arguments":{"mode":"update_step",'
                '"step_num":2,"status":"completed"}}</tool_call>'
                "<solution>observed</solution>"
            )
        }


class FakeA1MalformedFinalPlanUpdates:
    def go_stream(self, prompt):
        yield {"output": _MALFORMED_FINAL_UPDATES + "<solution>verified</solution>"}


class FakeA1MalformedPlanOnlyUpdates:
    def go_stream(self, prompt):
        yield {"output": _MALFORMED_FINAL_UPDATES}


class FakeA1RawPlanOnlyUpdate:
    def go_stream(self, prompt):
        yield {"output": '{"name":"TodoWrite","arguments":{"mode":"update_step","step_num":2,"status":"completed"}}'}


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

    assert [event.type for event in events] == [
        "trace",
        "trace",
        "todo_write",
        "enter_plan_mode",
        "exit_plan_mode",
        "done",
    ]
    assert events[2].metadata["payload"]["steps"][0]["title"] == "QC counts"
    assert events[3].content == "Review QC plan."
    assert events[3].metadata["approval_id"] == "approval-text"
    assert events[4].metadata == {"approval_id": "approval-text"}
    assert all("<tool_call>" not in (event.content or "") for event in events)


def test_adapter_maps_multiple_model_owned_final_updates_before_solution():
    adapter = BiomniRuntimeAdapter(
        a1_factory=FakeA1ExplicitFinalPlanUpdates,
        session_id="sess-1",
        run_id="run-1",
    )

    events = list(adapter.stream_message("inspect then report"))

    todo_payloads = [event.metadata["payload"] for event in events if event.type == "todo_write"]
    assert [payload.get("step_num") for payload in todo_payloads] == [None, 1, 2]
    assert [event.type for event in events].count("todo_write") == 3
    assert [event.type for event in events].index("final_answer") > max(
        index for index, event in enumerate(events) if event.type == "todo_write"
    )


def test_adapter_recovers_repeated_opener_updates_before_final_without_raw_leakage():
    adapter = BiomniRuntimeAdapter(
        a1_factory=FakeA1MalformedFinalPlanUpdates,
        session_id="sess-1",
        run_id="run-1",
    )

    events = list(adapter.stream_message("verify outputs"))

    assert [event.type for event in events].count("todo_write") == 4
    assert [event.metadata["payload"]["step_num"] for event in events if event.type == "todo_write"] == [
        1,
        2,
        3,
        4,
    ]
    assert max(index for index, event in enumerate(events) if event.type == "todo_write") < next(
        index for index, event in enumerate(events) if event.type == "final_answer"
    )
    assert all("<tool_call>" not in (event.content or "") for event in events)


def test_adapter_recovers_repeated_opener_plan_only_updates_without_raw_leakage():
    adapter = BiomniRuntimeAdapter(
        a1_factory=FakeA1MalformedPlanOnlyUpdates,
        session_id="sess-1",
        run_id="run-1",
    )

    events = list(adapter.stream_message("update progress"))

    assert [event.type for event in events].count("todo_write") == 4
    assert not any(event.type == "assistant_delta" and event.content for event in events)


def test_adapter_maps_whole_string_raw_plan_update_without_raw_leakage():
    adapter = BiomniRuntimeAdapter(
        a1_factory=FakeA1RawPlanOnlyUpdate,
        session_id="sess-1",
        run_id="run-1",
    )

    events = list(adapter.stream_message("update progress"))

    assert [event.type for event in events].count("todo_write") == 1
    todo = next(event for event in events if event.type == "todo_write")
    assert todo.metadata["payload"]["step_num"] == 2
    assert not any(event.type == "assistant_delta" and event.content for event in events)
