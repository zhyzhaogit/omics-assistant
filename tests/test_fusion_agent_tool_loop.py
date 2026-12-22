import json

from biomni.agent.tool_loop import ModelOwnedToolLoop, ToolExecutionResult


class RecordingActionProvider:
    def __init__(self, actions):
        self.actions = actions
        self.messages = []

    def __call__(self, message, context):
        self.messages.append(message)
        assert context["session_id"] == "sess-tool"
        assert context["run_id"] == "run-tool"
        return iter(self.actions)


def test_model_owned_tool_loop_executes_json_actions_and_emits_ordered_events(tmp_path):
    provider = RecordingActionProvider(
        [
            json.dumps(
                {
                    "type": "plan",
                    "steps": [{"id": "step-1", "title": "Compute pi", "status": "pending"}],
                }
            ),
            json.dumps(
                {
                    "type": "todo",
                    "payload": {
                        "mode": "create",
                        "steps": [{"id": "step-1", "content": "Compute pi"}],
                    },
                }
            ),
            json.dumps(
                {
                    "type": "tool_call",
                    "id": "call-1",
                    "tool_name": "execute_python",
                    "arguments": {"code": "print('pi=3.14159')"},
                }
            ),
            json.dumps({"type": "assistant_delta", "content": "pi="}),
            json.dumps({"type": "assistant_delta", "content": "3.14159"}),
            json.dumps({"type": "final_answer", "content": "pi is 3.14159"}),
        ]
    )
    tool_calls = []

    def execute_python(arguments, context):
        tool_calls.append((arguments, context))
        artifact = tmp_path / "results" / "pi.txt"
        artifact.parent.mkdir(parents=True)
        artifact.write_text("3.14159\n", encoding="utf-8")
        return ToolExecutionResult(
            stdout="pi=3.14159\n",
            stderr="precision warning\n",
            exit_code=0,
            artifacts=[
                {
                    "name": "pi.txt",
                    "path": "results/pi.txt",
                    "mime_type": "text/plain",
                    "size_bytes": 8,
                }
            ],
        )

    events = list(
        ModelOwnedToolLoop(
            action_provider=provider, tools={"execute_python": execute_python}, workspace=tmp_path
        ).stream_task(
            "使用 Python 计算 pi",
            session_id="sess-tool",
            run_id="run-tool",
        )
    )

    assert [event.type for event in events] == [
        "plan_created",
        "todo_write",
        "tool_call_started",
        "execution_stdout",
        "execution_stderr",
        "execution_completed",
        "artifact_created",
        "assistant_delta",
        "assistant_delta",
        "final_answer",
        "done",
    ]
    assert provider.messages == ["使用 Python 计算 pi"]
    assert tool_calls[0][0] == {"code": "print('pi=3.14159')"}
    assert tool_calls[0][1]["workspace"] == str(tmp_path)
    assert events[0].metadata["steps"][0]["id"] == "step-1"
    assert events[2].metadata == {"action_id": "call-1", "tool_name": "execute_python"}
    assert events[3].content == "pi=3.14159\n"
    assert events[4].content == "precision warning\n"
    assert events[5].metadata == {"action_id": "call-1", "tool_name": "execute_python", "exit_code": 0, "ok": True}
    assert events[6].metadata["path"] == "results/pi.txt"
    assert events[-2].content == "pi is 3.14159"
    assert events[-1].metadata == {"ok": True}


def test_model_owned_tool_loop_retries_invalid_actions_without_leaking_secrets():
    provider = RecordingActionProvider(
        [
            '{"type":"tool_call","tool_name":"execute_python","arguments":"api_key=sk-secret token=abc123 password=hunter2"}',
            {"type": "assistant_delta", "content": "recovered"},
            {"type": "final_answer", "content": "safe answer"},
        ]
    )

    events = list(
        ModelOwnedToolLoop(action_provider=provider, tools={}, max_invalid_actions=2).stream_task(
            "recover from invalid action",
            session_id="sess-tool",
            run_id="run-tool",
        )
    )

    assert [event.type for event in events] == ["error", "assistant_delta", "final_answer", "done"]
    assert events[0].metadata == {"error_code": "invalid_model_action", "retryable": True, "invalid_count": 1}
    assert events[0].content == "Invalid model action; retrying."
    serialized = json.dumps([event.to_dict() for event in events])
    assert "sk-secret" not in serialized
    assert "abc123" not in serialized
    assert "hunter2" not in serialized
    assert events[-1].metadata == {"ok": True}


def test_model_owned_tool_loop_fails_safely_after_repeated_invalid_actions():
    provider = RecordingActionProvider(
        [
            "not-json api_key=sk-secret",
            {"type": "tool_call", "tool_name": "missing", "arguments": {}},
        ]
    )

    events = list(
        ModelOwnedToolLoop(action_provider=provider, tools={}, max_invalid_actions=2).stream_task(
            "fail safely",
            session_id="sess-tool",
            run_id="run-tool",
        )
    )

    assert [event.type for event in events] == ["error", "error", "done"]
    assert events[0].metadata["retryable"] is True
    assert events[1].metadata == {"error_code": "invalid_model_action", "retryable": False, "invalid_count": 2}
    assert events[1].content == "Model action loop stopped after repeated invalid actions."
    serialized = json.dumps([event.to_dict() for event in events])
    assert "sk-secret" not in serialized
    assert events[-1].metadata == {"ok": False}


def test_model_owned_tool_loop_stops_after_configured_action_budget():
    provider = RecordingActionProvider(
        [
            {"type": "assistant_delta", "content": "step1 "},
            {"type": "assistant_delta", "content": "step2 "},
            {"type": "assistant_delta", "content": "step3 should not stream"},
        ]
    )

    events = list(
        ModelOwnedToolLoop(action_provider=provider, tools={}, max_actions=2).stream_task(
            "bounded workflow",
            session_id="sess-tool",
            run_id="run-tool",
        )
    )

    assert [event.type for event in events] == ["assistant_delta", "assistant_delta", "error", "done"]
    assert events[0].content == "step1 "
    assert events[1].content == "step2 "
    assert events[2].metadata == {"error_code": "model_action_budget_exceeded", "retryable": False, "max_actions": 2}
    assert events[2].content == "Model action loop stopped after reaching the configured action budget."
    assert events[-1].metadata == {"ok": False}
    assert "step3 should not stream" not in json.dumps([event.to_dict() for event in events])
