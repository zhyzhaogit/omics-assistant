"""LangGraph StateGraph native tool-calling loop with real-time streaming and token tracking."""

from __future__ import annotations

import hashlib
import json
import queue
import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Any, TypedDict
from uuid import uuid4

from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from omics_assistant.agent.context_budget import (
    DEFAULT_MAX_GENERATE_CALLS,
    HISTORICAL_OBSERVATION_HEAD_CHARS,
    HISTORICAL_OBSERVATION_KEEP_RECENT,
    HISTORICAL_OBSERVATION_MAX_CHARS,
    HISTORICAL_OBSERVATION_TAIL_CHARS,
    compute_recursion_limit,
    resolve_max_generate_calls,
)
from omics_assistant.agent.token_usage import parse_token_usage
from services.agent_runtime.app.native_agent.tools import RunCancelledSignal, RunToolContext, approval_tool_result

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from langchain_core.tools import StructuredTool

    from services.agent_runtime.app.native_agent.checkpointer import SqliteCheckpointSaver

_STREAM_DONE = object()
_MAX_TOOL_CALLS_BEFORE_WARNING = 8


class NativeAgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]


@dataclass
class RunUsageTracker:
    generate_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    last_input_tokens: int = 0
    token_usage_complete: bool = True

    def record(self, message: Any) -> None:
        self.generate_calls += 1
        meta = getattr(message, "usage_metadata", None)
        has_usage_counts = isinstance(meta, dict) and any(
            meta.get(key)
            for key in ("input_tokens", "output_tokens", "prompt_tokens", "completion_tokens", "total_tokens")
        )
        if not has_usage_counts:
            resp_meta = getattr(message, "response_metadata", None)
            if isinstance(resp_meta, dict):
                fallback = resp_meta.get("token_usage") or resp_meta.get("usage")
                if isinstance(fallback, dict):
                    meta = fallback
        counts = parse_token_usage(meta if isinstance(meta, dict) else {})
        self.input_tokens += counts.input_tokens
        self.output_tokens += counts.output_tokens
        self.total_tokens += counts.total_tokens
        if counts.input_tokens > 0:
            self.last_input_tokens = counts.input_tokens
        self.token_usage_complete = self.token_usage_complete and counts.complete

    def to_dict(self) -> dict[str, int | bool]:
        return {
            "generate_calls": self.generate_calls,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.total_tokens,
            "last_input_tokens": self.last_input_tokens,
            "token_usage_complete": self.generate_calls > 0 and self.token_usage_complete,
        }


def extract_text_content(content: Any) -> str:
    """Normalize plain strings or multimodal/Responses-API content block lists into text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                block_type = str(block.get("type") or "")
                if block_type in {"text", "output_text"} and isinstance(block.get("text"), str):
                    parts.append(block["text"])
        return "".join(parts)
    return ""


def _compact_used_searches(messages: list[BaseMessage], max_chars: int) -> None:
    """Keep ranked IDs after a later model turn successfully reads a search match."""
    completed = set()
    selected = set()
    for index in reversed(range(len(messages))):
        message = messages[index]
        if isinstance(message, AIMessage):
            for call in message.tool_calls:
                if call["name"] == "read_skill" and call.get("id") in completed:
                    skill_id = call["args"].get("skill_id")
                    if isinstance(skill_id, str):
                        selected.add(skill_id)
            continue
        if not isinstance(message, ToolMessage) or message.status != "success":
            continue
        if message.name == "read_skill":
            completed.add(message.tool_call_id)
            continue
        if message.name != "search_skills" or not selected or len(message.content) <= max_chars:
            continue
        try:
            ids = [item["id"] for item in json.loads(message.content)["matches"]]
            if selected.isdisjoint(ids):
                continue
        except (ValueError, TypeError, KeyError):
            continue
        summary = json.dumps({"matched_ids": ids}, ensure_ascii=False, separators=(",", ":"))
        if len(summary) < len(message.content):
            messages[index] = message.model_copy(update={"content": summary})


def _is_user_edit(tool_name: str | None, text: str) -> bool:
    return tool_name in {"enter_plan_mode", "request_package_install"} and text.startswith("USER_EDIT_AND_RESUME:")


def compact_tool_messages(
    messages: list[BaseMessage],
    *,
    keep_recent: int = HISTORICAL_OBSERVATION_KEEP_RECENT,
    max_chars: int = HISTORICAL_OBSERVATION_MAX_CHARS,
) -> list[BaseMessage]:
    """Reduce repeated context in the model input, preserving the checkpoint and tool pairs."""
    compacted = list(messages)
    _compact_used_searches(compacted, max_chars)
    tool_indices = [idx for idx, msg in enumerate(messages) if isinstance(msg, ToolMessage)]
    if len(tool_indices) <= keep_recent:
        return compacted
    for idx in tool_indices[:-keep_recent] if keep_recent > 0 else tool_indices:
        msg = compacted[idx]
        text = extract_text_content(msg.content)
        if len(text) <= max_chars or _is_user_edit(msg.name, text):
            continue
        head = text[:HISTORICAL_OBSERVATION_HEAD_CHARS]
        tail = text[-HISTORICAL_OBSERVATION_TAIL_CHARS:]
        omitted = max(0, len(text) - len(head) - len(tail))
        new_text = f"{head}\n... [earlier tool output compacted: {omitted} chars omitted] ...\n{tail}"
        compacted[idx] = msg.model_copy(update={"content": new_text})
    return compacted


def _record_skill_inputs(ctx: RunToolContext, original: list[BaseMessage], prepared: list[BaseMessage]) -> None:
    """Commit new reads once, at the boundary where they reach the model."""
    pending = ctx.pending_skill_reads
    if not pending or ctx.provenance_tracker is None:
        return
    delivered = []
    # Only the last tool batch is new. Earlier reads have already been accounted for.
    for index in range(len(original) - 1, -1, -1):
        message = original[index]
        if not isinstance(message, ToolMessage):
            break
        if message.name != "read_skill" or message.status != "success":
            continue
        doc = pending.pop(message.tool_call_id, None)
        if doc is None:
            continue
        if prepared[index] is not message:
            # Intersect the retained head/tail with the document, excluding wrappers and notices.
            start, end = doc["_body_span"]
            text = extract_text_content(message.content)
            head = text[start : min(end, HISTORICAL_OBSERVATION_HEAD_CHARS)]
            tail = text[max(start, len(text) - HISTORICAL_OBSERVATION_TAIL_CHARS) : end]
            doc["delivered_sha256"] = hashlib.sha256((head + tail).encode()).hexdigest()
            doc["truncated"] = doc["truncated"] or len(head) + len(tail) < end - start
            if not head and not tail:
                doc["delivery"] = "omitted"
        delivered.append(doc)
    ctx.provenance_tracker.record_loaded_skills(delivered[::-1], ctx.skill_view.documents, ctx.skill_view.know_how_dir)
    ctx.pending_skill_reads = None


def _build_conversation_messages(
    *,
    system_prompt: str,
    user_message: str,
    history: list[dict[str, str]] | None = None,
    approved_plan: dict[str, Any] | None = None,
) -> list[BaseMessage]:
    messages: list[BaseMessage] = [SystemMessage(content=system_prompt)]
    for turn in history or []:
        if not isinstance(turn, dict):
            continue
        role = str(turn.get("role") or "").strip().lower()
        content = str(turn.get("content") or "")
        if not content:
            continue
        if role == "user":
            messages.append(HumanMessage(content=content))
        elif role == "assistant":
            messages.append(AIMessage(content=content))
    messages.append(HumanMessage(content=user_message))
    if approved_plan is not None:
        # Mirror the live tool exchange so the original request to pause has been satisfied.
        call_id = f"call_{uuid4().hex[:24]}"
        call = {"name": "enter_plan_mode", "id": call_id, "args": approved_plan["args"]}
        result = approval_tool_result(approved_plan["action"], approved_plan.get("feedback"), approval_kind="plan")
        messages.append(AIMessage(content="", tool_calls=[call]))
        messages.append(ToolMessage(content=result, name="enter_plan_mode", tool_call_id=call_id))
    return messages


def _merge_stream_chunk(acc: AIMessageChunk | None, chunk: AIMessage) -> AIMessageChunk:
    if not isinstance(chunk, AIMessageChunk):
        chunk = AIMessageChunk(
            content=chunk.content,
            additional_kwargs=dict(chunk.additional_kwargs or {}),
            response_metadata=dict(chunk.response_metadata or {}),
            tool_calls=list(chunk.tool_calls or []),
            invalid_tool_calls=list(getattr(chunk, "invalid_tool_calls", None) or []),
            usage_metadata=getattr(chunk, "usage_metadata", None),
            id=chunk.id,
        )
    return chunk if acc is None else acc + chunk


def _finalize_ai_message(acc: AIMessageChunk | None) -> AIMessage:
    if acc is None:
        return AIMessage(content="")
    return AIMessage(
        content=acc.content,
        additional_kwargs=dict(acc.additional_kwargs or {}),
        response_metadata=dict(acc.response_metadata or {}),
        tool_calls=list(acc.tool_calls or []),
        invalid_tool_calls=list(getattr(acc, "invalid_tool_calls", None) or []),
        usage_metadata=getattr(acc, "usage_metadata", None),
        id=acc.id,
    )


_FINISH_FIELDS = (
    "finish_reason",
    "normalized_finish_reason",
    "stop_reason",
    "stopReason",
    "done_reason",
    "status",
    "finish_state",
)
_COMPLETE_REASONS = {
    "tool_calls",
    "tool_call",
    "tool_use",
    "function_call",
    "stop",
    "end_turn",
    "stop_sequence",
    "completed",
}
_INCOMPLETE_REASONS = {
    "length",
    "max_tokens",
    "max_output_tokens",
    "incomplete",
    "failed",
    "cancelled",
    "error",
    "content_filter",
    "content_filtered",
    "guardrail_intervened",
    "refusal",
    "context_exceeded",
    "model_context_window_exceeded",
    "pause_turn",
    "suspended",
    "malformed_model_output",
    "malformed_tool_use",
}


def _finish_reasons(message: AIMessage) -> list[str]:
    # Chunk addition concatenates repeated metadata strings. Inspect each signal before merging.
    return [
        value.strip().lower()
        for metadata in (message.response_metadata, message.additional_kwargs)
        for key in _FINISH_FIELDS
        if isinstance(value := metadata.get(key), str)
    ]


def _stream_tool_error(chunk: AIMessageChunk) -> str | None:
    for call in chunk.tool_call_chunks:
        # acc.tool_calls may already contain a dict repaired by parse_partial_json.
        try:
            args = json.loads(call["args"] or "")
        except (ValueError, TypeError, RecursionError):
            return "invalid_tool_arguments"
        if not isinstance(args, dict) or not call["name"]:
            return "invalid_tool_arguments"
    return None


def _stream_model_response(
    bound_llm: Any,
    messages: list[BaseMessage],
    *,
    ctx: RunToolContext,
    emit: Callable[[dict[str, Any]], None],
) -> tuple[AIMessage, str | None]:
    acc: AIMessageChunk | None = None
    stream_fn = getattr(bound_llm, "stream", None)
    streaming = callable(stream_fn)
    chunks = stream_fn(messages) if streaming else (bound_llm.invoke(messages),)
    failure = None
    pending_tool_deltas = False
    streamed_tools = False
    for chunk in chunks:
        if ctx.cancel_event.is_set():
            raise RunCancelledSignal()
        delta_text = extract_text_content(getattr(chunk, "content", ""))
        if delta_text:
            emit({"type": "assistant_delta", "content": delta_text, "metadata": {}})
        if not isinstance(chunk, AIMessage):
            if not streaming:
                return AIMessage(content=delta_text), None
            continue
        if isinstance(chunk, AIMessageChunk) and chunk.tool_call_chunks:
            streamed_tools = True
            # LangChain also synthesizes unindexed chunks from structured tool_calls.
            # Its raw delta parser sets invalid_tool_calls even when the list is empty.
            # Check before addition, which reparses both forms and loses this distinction.
            if "invalid_tool_calls" in chunk.model_fields_set or any(
                call["index"] is not None for call in chunk.tool_call_chunks
            ):
                pending_tool_deltas = True
        for reason in _finish_reasons(chunk):
            if reason in _INCOMPLETE_REASONS:
                failure = failure or reason
            if reason in _COMPLETE_REASONS:
                pending_tool_deltas = False
        if not streaming and not isinstance(chunk, AIMessageChunk):
            return chunk, failure
        acc = _merge_stream_chunk(acc, chunk)
    # LangChain can append chunk_position="last" on EOF without a provider finish event.
    if pending_tool_deltas:
        failure = failure or "missing_finish_reason"
    if streamed_tools and acc is not None:
        failure = failure or _stream_tool_error(acc)
    return _finalize_ai_message(acc), failure


def stream_native_agent_events(
    *,
    llm: Any,
    tools: list[StructuredTool],
    system_prompt: str,
    user_message: str,
    history: list[dict[str, str]] | None,
    ctx: RunToolContext,
    checkpointer: SqliteCheckpointSaver,
    approved_plan: dict[str, Any] | None = None,
    max_generate_calls: int | None = None,
    usage_out: RunUsageTracker | None = None,
) -> Iterator[dict[str, Any]]:
    """Run the LangGraph native tool-calling loop, yielding event dicts in real time."""
    event_queue: queue.Queue[Any] = queue.Queue()
    usage = usage_out or RunUsageTracker()
    limit = (
        max_generate_calls
        if isinstance(max_generate_calls, int) and max_generate_calls >= 1
        else resolve_max_generate_calls(DEFAULT_MAX_GENERATE_CALLS)
    )
    tool_map = {tool.name: tool for tool in tools}
    bound_llm = llm.bind_tools(tools) if tools else llm
    dispatched_tool_calls = 0

    stream_closed = threading.Event()

    def emit(payload: dict[str, Any]) -> None:
        if not stream_closed.is_set():
            event_queue.put(payload)

    # Wire tool event emission directly to the live SSE queue.
    original_emit = ctx.emit_event

    def _forwarded_emit(payload: dict[str, Any]) -> None:
        if stream_closed.is_set():
            return
        if original_emit is not emit:
            original_emit(payload)
        emit(payload)

    ctx.emit_event = _forwarded_emit

    def model_node(state: NativeAgentState) -> dict[str, list[BaseMessage]]:
        if ctx.cancel_event.is_set():
            raise RunCancelledSignal()
        if usage.generate_calls >= limit:
            ctx.terminate_run = True
            err = {
                "type": "error",
                "content": "本轮已达到智能体执行轮次上限，任务尚未完成。已有文件和执行记录已保留，可继续处理。",
                "metadata": {"error_code": "agent_iteration_limit", "retryable": False, "limit": limit},
            }
            ctx.terminal_error = err
            emit(err)
            return {"messages": []}

        prepared = compact_tool_messages(list(state["messages"]))
        if usage.generate_calls == limit - 1:
            prepared.append(
                SystemMessage(
                    content=(
                        "[FINAL TURN]: This is the last generation turn available. Do not call `execute_code`; "
                        "synthesize all verified results and output files into a clear final answer."
                    )
                )
            )
        elif ctx.stuck_tracker.force_wrap_up:
            prepared.append(
                SystemMessage(
                    content=(
                        "[WRAP-UP REQUIRED]: Repeated execution attempts hit an unresolvable constraint. "
                        "Stop calling `execute_code` and summarize all verified findings and objective limitations."
                    )
                )
            )

        ai_msg: AIMessage | None = None
        for attempt in range(3):
            if ctx.cancel_event.is_set():
                raise RunCancelledSignal()
            if usage.generate_calls >= limit:
                ctx.terminate_run = True
                err = {
                    "type": "error",
                    "content": "本轮已达到智能体执行轮次上限，任务尚未完成。已有文件和执行记录已保留，可继续处理。",
                    "metadata": {"error_code": "agent_iteration_limit", "retryable": False, "limit": limit},
                }
                ctx.terminal_error = err
                emit(err)
                return {"messages": []}
            _record_skill_inputs(ctx, state["messages"], prepared)
            candidate = None
            try:
                candidate, reason = _stream_model_response(bound_llm, prepared, ctx=ctx, emit=emit)
            finally:
                usage.record(candidate)
            # A truncated batch can still contain parseable calls or partial answer text.
            if reason:
                ctx.terminate_run = True
                err = {
                    "type": "error",
                    "content": f"模型响应未完整生成（{reason}），本轮已停止。",
                    "metadata": {"error_code": "agent_response_protocol_error", "retryable": False},
                }
                ctx.terminal_error = err
                emit(err)
                return {"messages": []}
            invalid_calls = list(getattr(candidate, "invalid_tool_calls", None) or [])
            if candidate.tool_calls:
                if invalid_calls:
                    emit(
                        {
                            "type": "trace",
                            "content": f"Skipped {len(invalid_calls)} malformed tool call(s) alongside valid calls.",
                            "metadata": {"phase": "tool_call_partial_invalid", "invalid_count": len(invalid_calls)},
                        }
                    )
                ai_msg = candidate
                break
            final_text = extract_text_content(candidate.content).strip()
            if invalid_calls:
                if attempt < 2 and usage.generate_calls < limit:
                    emit(
                        {
                            "type": "trace",
                            "content": "Model returned malformed tool call arguments; retrying with valid JSON instruction.",
                            "metadata": {
                                "phase": "tool_call_retry",
                                "attempt": attempt + 1,
                                "invalid_count": len(invalid_calls),
                            },
                        }
                    )
                    prepared = [
                        *prepared,
                        SystemMessage(
                            content=(
                                "[Protocol Correction]: Your previous tool call could not be parsed as valid JSON "
                                f"({len(invalid_calls)} invalid call(s)). Re-emit the tool call with strictly valid "
                                "JSON arguments matching the tool schema, or reply directly in plain text."
                            )
                        ),
                    ]
                    continue
                ctx.terminate_run = True
                err = {
                    "type": "error",
                    "content": "智能体连续返回了格式异常的工具调用参数，本轮已停止。",
                    "metadata": {
                        "error_code": "agent_response_protocol_error",
                        "retryable": False,
                        "invalid_count": len(invalid_calls),
                    },
                }
                ctx.terminal_error = err
                emit(err)
                return {"messages": []}
            if not final_text and not ctx.terminate_run:
                if attempt < 1 and usage.generate_calls < limit:
                    prepared = [
                        *prepared,
                        SystemMessage(
                            content=(
                                "[Protocol Correction]: Your previous response was empty. Provide a concise "
                                "plain-text final answer, even for file delivery. Confirm only verified filenames "
                                "from tool results. Do not repeat successful operations with side effects. "
                                "Invoke a tool only if further work or verification is needed."
                            )
                        ),
                    ]
                    continue
                ctx.terminate_run = True
                err = {
                    "type": "error",
                    "content": "智能体返回了空响应，本轮未产生有效答复。",
                    "metadata": {"error_code": "empty_model_response", "retryable": False},
                }
                ctx.terminal_error = err
                emit(err)
                return {"messages": []}
            ai_msg = candidate
            break

        if ai_msg is None:
            return {"messages": []}
        if not ai_msg.tool_calls:
            final_text = extract_text_content(ai_msg.content).strip()
            if final_text and not ctx.terminate_run:
                emit({"type": "final_answer", "content": final_text, "metadata": {}})
        return {"messages": [ai_msg]}

    def tools_node(state: NativeAgentState) -> dict[str, list[BaseMessage]]:
        nonlocal dispatched_tool_calls
        last = state["messages"][-1]
        if not isinstance(last, AIMessage) or not last.tool_calls:
            return {"messages": []}
        ctx.pending_skill_reads = {}
        outputs: list[BaseMessage] = []
        user_edited = False
        execution_failed = False
        for call in last.tool_calls:
            if ctx.cancel_event.is_set():
                raise RunCancelledSignal()
            tool_name = str(call.get("name") or "")
            tool_args = call.get("args") if isinstance(call.get("args"), dict) else {}
            call_id = str(call.get("id") or f"call-{dispatched_tool_calls + 1}")
            skip_reason = None
            if user_edited:
                skip_reason = "Skipped because the user modified the plan after this call was generated."
            elif execution_failed and tool_name not in ("search_skills", "read_skill"):
                skip_reason = (
                    "Skipped because an earlier execution failed. Review the failure and decide what to do next."
                )
            if skip_reason:
                outputs.append(
                    ToolMessage(
                        content=skip_reason,
                        tool_call_id=call_id,
                        name=tool_name,
                        status="error",
                    )
                )
                continue
            dispatched_tool_calls += 1
            if dispatched_tool_calls == _MAX_TOOL_CALLS_BEFORE_WARNING:
                emit(
                    {
                        "type": "trace",
                        "content": (
                            f"Agent has made {dispatched_tool_calls} tool calls. "
                            "Consider providing your best answer with uncertainty caveats."
                        ),
                        "metadata": {"phase": "tool_loop_warning", "count": dispatched_tool_calls},
                    }
                )
            tool = tool_map.get(tool_name)
            if tool is None:
                err_text = f"ERROR: Unknown tool `{tool_name}`."
                emit(
                    {
                        "type": "tool_call_started",
                        "content": json.dumps(tool_args, ensure_ascii=False),
                        "metadata": {"tool_name": tool_name, "tool_call_id": call_id},
                    }
                )
                emit(
                    {
                        "type": "tool_result",
                        "content": err_text,
                        "metadata": {"tool_name": tool_name, "tool_call_id": call_id, "ok": False},
                    }
                )
                outputs.append(
                    ToolMessage(
                        content=err_text,
                        tool_call_id=call_id,
                        name=tool_name,
                        status="error",
                    )
                )
                continue
            is_mcp_tool = tool_name.startswith("mcp__")
            if not is_mcp_tool:
                emit(
                    {
                        "type": "tool_call_started",
                        "content": json.dumps(tool_args, ensure_ascii=False),
                        "metadata": {"tool_name": tool_name, "tool_call_id": call_id},
                    }
                )
            ctx.active_tool_call_id = call_id
            ctx.execute_tool_result_emitted = False
            try:
                result = tool.invoke(tool_args)
                result_text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
                user_edited = _is_user_edit(tool_name, result_text)
                if tool_name == "execute_code" and ctx.execute_tool_result_emitted:
                    status = "success" if ctx.last_execution_ok else "error"
                elif result_text.startswith(("ERROR:", "APPROVAL_TIMEOUT:", "PACKAGE_INSTALL_FAILED")):
                    status = "error"
                else:
                    status = "success"
            except RunCancelledSignal:
                raise
            except Exception as exc:
                result_text = f"ERROR: Tool `{tool_name}` failed: {exc}"
                status = "error"
            finally:
                already_emitted = ctx.execute_tool_result_emitted
                ctx.active_tool_call_id = None
                ctx.execute_tool_result_emitted = False
            if tool_name == "execute_code" and status == "error":
                execution_failed = True
            if not is_mcp_tool and not (tool_name == "execute_code" and already_emitted):
                emit(
                    {
                        "type": "tool_result",
                        "content": result_text[:4000],
                        "metadata": {
                            "tool_name": tool_name,
                            "tool_call_id": call_id,
                            "ok": status == "success",
                        },
                    }
                )
            outputs.append(
                ToolMessage(
                    content=result_text,
                    tool_call_id=call_id,
                    name=tool_name,
                    status=status,
                )
            )
            if ctx.terminate_run:
                break
        return {"messages": outputs}

    def route_after_model(state: NativeAgentState) -> str:
        if ctx.terminate_run or ctx.cancel_event.is_set():
            return END
        if not state["messages"]:
            return END
        last = state["messages"][-1]
        if isinstance(last, AIMessage) and last.tool_calls:
            return "tools"
        return END

    def route_after_tools(_state: NativeAgentState) -> str:
        if ctx.terminate_run or ctx.cancel_event.is_set():
            return END
        return "model"

    graph_builder = StateGraph(NativeAgentState)
    graph_builder.add_node("model", model_node)
    graph_builder.add_node("tools", tools_node)
    graph_builder.add_edge(START, "model")
    graph_builder.add_conditional_edges("model", route_after_model, {"tools": "tools", END: END})
    graph_builder.add_conditional_edges("tools", route_after_tools, {"model": "model", END: END})
    graph = graph_builder.compile(checkpointer=checkpointer)

    initial_messages = _build_conversation_messages(
        system_prompt=system_prompt,
        user_message=user_message,
        history=history,
        approved_plan=approved_plan,
    )
    # Fusion restores the full conversation from its durable approval checkpoint.
    # Reusing a graph thread would append it to the abandoned tool exchange.
    thread_id = f"{ctx.session_id}:{ctx.run_id}:{uuid4().hex}"
    config = {
        "recursion_limit": compute_recursion_limit(limit),
        "configurable": {"thread_id": thread_id},
    }

    worker_error: list[BaseException] = []

    def _run_graph() -> None:
        try:
            graph.invoke({"messages": initial_messages}, config=config)
        except BaseException as exc:
            worker_error.append(exc)
        finally:
            event_queue.put(_STREAM_DONE)

    worker = threading.Thread(target=_run_graph, name=f"native-agent-{ctx.run_id[:12]}", daemon=True)
    worker.start()
    stream_finished = False
    try:
        while True:
            item = event_queue.get()
            if item is _STREAM_DONE:
                stream_finished = True
                break
            yield item
    finally:
        stream_closed.set()
        if not stream_finished:
            ctx.cancel_event.set()
            ctx.plan_approval_gate.cancel()
        worker.join(timeout=2.0)
        if not worker.is_alive():
            ctx.emit_event = original_emit

    if worker_error:
        exc = worker_error[0]
        if isinstance(exc, RunCancelledSignal):
            raise exc
        raise exc
