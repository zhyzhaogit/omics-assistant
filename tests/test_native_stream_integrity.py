"""Exercise provider chunks through the native adapter with a recording executor."""

import pytest
from anthropic.types import RawContentBlockDeltaEvent, RawContentBlockStartEvent, RawMessageDeltaEvent
from langchain_anthropic import ChatAnthropic
from langchain_core.messages import AIMessage, AIMessageChunk

from services.agent_runtime.app.native_agent import NativeAgentAdapter, SkillRegistry

ARGS = '{"code":"print(1)"}'
CALL = {"name": "execute_code", "id": "c0", "args": {"code": "print(1)"}}


def _chunk(args=ARGS, index=0):
    return AIMessageChunk(
        content="", tool_call_chunks=[{"name": "execute_code", "id": f"c{index}", "index": index, "args": args}]
    )


def _end(**metadata):
    return AIMessageChunk(content="", response_metadata=metadata, chunk_position="last")


def _check(tmp_path, chunks, *, complete=False, invoke=False):
    calls = []

    class Model:
        turns = 0

        def bind_tools(self, tools):
            return self

        def invoke(self, messages):
            self.turns += 1
            return chunks[0] if self.turns == 1 else AIMessage(content="done")

    class StreamingModel(Model):
        def stream(self, messages):
            self.turns += 1
            yield from chunks if self.turns == 1 else [AIMessage(content="done")]

    class Executor:
        def stream_execute(self, **kwargs):
            calls.append(kwargs["code"])
            yield {"type": "execution_started", "content": kwargs["code"], "metadata": {"run_id": "run"}}
            yield {
                "type": "execution_completed",
                "metadata": {"run_id": "run", "ok": True, "exit_code": 0, "timed_out": False, "cancelled": False},
            }

    adapter = NativeAgentAdapter(
        session_id="session",
        run_id="run",
        workspace_path=str(tmp_path),
        llm_factory=Model if invoke else StreamingModel,
        executor_client=Executor(),
        mcp_tools_builder=lambda **kwargs: ([], []),
        skill_registry=SkillRegistry(),
    )
    try:
        events = list(adapter.stream_message("Run a synthetic calculation"))
    finally:
        adapter.close()
    assert calls == (["print(1)"] if complete else [])
    assert events[-1].type == "done" and events[-1].metadata["ok"] is complete
    assert any(e.type == "tool_call_started" for e in events) is complete
    assert any(e.type == "final_answer" for e in events) is complete
    if not complete:
        assert events[-1].metadata["usage"]["generate_calls"] == 1
        assert [e.metadata["error_code"] for e in events if e.type == "error"] == ["agent_response_protocol_error"]


@pytest.mark.parametrize(
    "args,reason,complete",
    [
        (ARGS[:-1], "max_tokens", False),
        (ARGS, "max_tokens", False),
        (ARGS[:-1], "tool_use", False),
        (ARGS[:-1], None, False),
        (ARGS, None, False),
        (ARGS, "tool_use", True),
    ],
)
def test_anthropic_json_deltas(tmp_path, args, reason, complete):
    model = ChatAnthropic.model_construct()
    events = [
        RawContentBlockStartEvent(
            type="content_block_start",
            index=0,
            content_block={"type": "tool_use", "id": "c0", "name": "execute_code", "input": {}},
        ),
        *(
            RawContentBlockDeltaEvent(
                type="content_block_delta", index=0, delta={"type": "input_json_delta", "partial_json": part}
            )
            for part in (args[:10], args[10:])
        ),
    ]
    if reason:
        events.append(
            RawMessageDeltaEvent(
                type="message_delta", delta={"stop_reason": reason, "stop_sequence": None}, usage={"output_tokens": 15}
            )
        )
    start = None
    chunks = []
    for event in events:
        chunk, start = model._make_message_chunk_from_anthropic_event(
            event, coerce_content_to_string=False, block_start_event=start
        )
        if chunk is not None:
            chunks.append(chunk)
    _check(tmp_path, chunks, complete=complete)


@pytest.mark.parametrize(
    "chunks",
    [
        [_chunk()],
        [_chunk(), _end()],
        [_chunk(ARGS[:-1], None)],
        [_chunk(ARGS, None)],
        [_chunk(), _end(finish_reason="tool_calls"), _chunk(ARGS, 1)],
        [_chunk(), _end(stopReason="max_tokens")],
        [_chunk(ARGS[:-1]), _end(finish_reason="tool_calls")],
        [_chunk(), _chunk(ARGS[:-1], 1), _end(status="completed")],
        [_chunk(), _chunk("{bad", 1), _end(finish_reason="tool_calls")],
        [_chunk(), _end(finish_reason="length"), _end(finish_reason="stop")],
        [AIMessage(content="draft", tool_calls=[CALL], response_metadata={"stop_reason": "max_tokens"})],
        [
            AIMessage(
                content="draft",
                tool_calls=[CALL],
                response_metadata={"finish_reason": "tool_calls", "status": "incomplete"},
            )
        ],
        [AIMessageChunk(content="draft"), _end(normalized_finish_reason="length")],
    ],
)
def test_unfinished_response_stops_whole_turn(tmp_path, chunks):
    _check(tmp_path, chunks)


@pytest.mark.parametrize(
    "chunks",
    [
        [_chunk(), _end(finish_reason="tool_calls")],
        [_chunk(), _end(status="completed")],
        [AIMessage(content="", tool_calls=[CALL])],
        [AIMessageChunk(content="", tool_calls=[CALL])],
    ],
)
def test_complete_calls_dispatch_once(tmp_path, chunks):
    _check(tmp_path, chunks, complete=True)


@pytest.mark.parametrize("metadata,complete", [({}, True), ({"normalized_finish_reason": "length"}, False)])
def test_invoke_finish_metadata(tmp_path, metadata, complete):
    _check(
        tmp_path, [AIMessage(content="", tool_calls=[CALL], response_metadata=metadata)], complete=complete, invoke=True
    )
