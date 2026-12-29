from __future__ import annotations

import hashlib
import json
import threading
import time
from typing import TYPE_CHECKING, Annotated, Any, TypedDict
from urllib.error import HTTPError

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage
from langchain_core.utils.function_calling import convert_to_openai_tool
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from omics_assistant.agent.plan_approval import PlanApprovalGate

if TYPE_CHECKING:
    from pathlib import Path

from services.agent_runtime.app.main import create_app as create_runtime_app
from services.agent_runtime.app.native_agent import (
    NativeAgentAdapter,
    SkillRegistry,
    SqliteCheckpointSaver,
)
from services.agent_runtime.app.native_agent.engine import (
    compact_tool_messages,
    extract_text_content,
    stream_native_agent_events,
)
from services.agent_runtime.app.native_agent.mcp_tools import _sanitize_tool_name, build_mcp_tools
from services.agent_runtime.app.native_agent.prompts import build_system_prompt
from services.agent_runtime.app.native_agent.tools import (
    RunCancelledSignal,
    RunToolContext,
    build_core_tools,
    validate_package_install_request,
)
from services.agent_runtime.app.provenance import RunProvenanceTracker
from services.mcp_registry import McpServerSpec


class _FakeBoundModel:
    def __init__(self, turns: list[list[Any] | AIMessage], tools: list[Any], recorded_inputs: list[list[Any]]):
        self._turns = turns
        self.tools = tools
        self._recorded_inputs = recorded_inputs

    def stream(self, messages: list[Any]):
        self._recorded_inputs.append(list(messages))
        idx = len(self._recorded_inputs) - 1
        item = self._turns[idx] if idx < len(self._turns) else AIMessage(content="done")
        if isinstance(item, list):
            yield from item
        else:
            yield item


class _FakeChatModel:
    def __init__(self, turns: list[list[Any] | AIMessage]):
        self._turns = turns
        self.bound_tools: list[Any] = []
        self.recorded_inputs: list[list[Any]] = []

    def bind_tools(self, tools: list[Any]):
        self.bound_tools = list(tools)
        return _FakeBoundModel(self._turns, self.bound_tools, self.recorded_inputs)


class _FakeStreamingExecutor:
    def __init__(self, outcomes: list[list[dict[str, Any]] | Exception]):
        self._outcomes = list(outcomes)
        self.calls: list[dict[str, Any]] = []
        self.installed: list[dict[str, Any]] = []
        self.cancelled_runs: list[str] = []

    def stream_execute(self, **kwargs: Any):
        self.calls.append(dict(kwargs))
        outcome = self._outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        yield from outcome

    def install_project_packages(
        self, env_id: str, *, ecosystem: str, packages: list[str], source: str | None = None
    ) -> dict[str, Any]:
        req = {"env_id": env_id, "ecosystem": ecosystem, "packages": packages, "source": source}
        self.installed.append(req)
        return {"ok": True, "installed": packages, "duration_seconds": 0.25}

    def list_project_packages(self, env_id: str) -> dict[str, Any]:
        return {
            "env_id": env_id,
            "python": {"packages": [{"name": "scanpy", "version": "1.10.2"}]},
            "r": {"packages": []},
        }

    def cancel_run(self, run_id: str, *, fence: bool) -> dict[str, bool]:
        self.cancelled_runs.append(run_id)
        return {"accepted": True, "terminated": True, "namespace_reset": True}


def _make_tool_ctx(
    tmp_path: Path,
    *,
    executor_client: Any | None = None,
    execution_mode: str = "run",
    skill_registry: SkillRegistry | None = None,
    task_context: dict[str, Any] | None = None,
    events: list[dict[str, Any]] | None = None,
    tracker: RunProvenanceTracker | None = None,
) -> tuple[RunToolContext, list[dict[str, Any]]]:
    recorded = events if events is not None else []
    registry = skill_registry or SkillRegistry()
    view, _ = registry.build_run_view(task_context)
    ctx = RunToolContext(
        session_id="sess-test",
        run_id="run-test",
        workspace_path=str(tmp_path),
        executor_client=executor_client,
        executor_timeout_seconds=30,
        env_id="proj-1",
        tenant_uid=1001,
        execution_mode=execution_mode,
        plan_approval_gate=PlanApprovalGate(),
        cancel_event=threading.Event(),
        skill_view=view,
        provenance_tracker=tracker,
        emit_event=recorded.append,
    )
    return ctx, recorded


def _parse_sse_events(body: str) -> list[dict[str, Any]]:
    parsed: list[dict[str, Any]] = []
    for block in body.split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data: "):
                parsed.append(json.loads(line[6:]))
    return parsed


# --- 1. SqliteCheckpointSaver tests ----------------------------------------


def test_sqlite_checkpointer_roundtrip_persistence_and_langgraph(tmp_path: Path):
    db_file = tmp_path / "cp.sqlite3"

    class S(TypedDict):
        messages: Annotated[list[Any], add_messages]

    saver = SqliteCheckpointSaver(db_file)
    builder = StateGraph(S)
    builder.add_node("echo", lambda st: {"messages": [AIMessage(content=f"echo:{st['messages'][-1].content}")]})
    builder.add_edge(START, "echo")
    builder.add_edge("echo", END)
    graph = builder.compile(checkpointer=saver)

    cfg = {"configurable": {"thread_id": "t-1"}}
    result = graph.invoke({"messages": [HumanMessage(content="hi")]}, config=cfg)
    assert result["messages"][-1].content == "echo:hi"
    snap = saver.export_thread_snapshot("t-1")
    assert snap is not None and snap["message_count"] == 2
    saver.close()

    # Reopen from disk and verify durable checkpoint restoration
    reopened = SqliteCheckpointSaver(db_file)
    try:
        tup = reopened.get_tuple({"configurable": {"thread_id": "t-1", "checkpoint_ns": ""}})
        assert tup is not None
        assert len(tup.checkpoint["channel_values"]["messages"]) == 2

        listed = list(reopened.list({"configurable": {"thread_id": "t-1"}}, limit=2))
        assert len(listed) == 2
        before_first = list(reopened.list({"configurable": {"thread_id": "t-1"}}, before=listed[0].config))
        assert len(before_first) >= 1

        reopened.put_writes(tup.config, [("custom_chan", {"k": "v"})], task_id="task-1")
        with_writes = reopened.get_tuple(tup.config)
        assert with_writes is not None
        assert any(c == "custom_chan" and v == {"k": "v"} for _tid, c, v in (with_writes.pending_writes or []))

        reopened.delete_thread("t-1")
        assert reopened.get_tuple({"configurable": {"thread_id": "t-1", "checkpoint_ns": ""}}) is None
    finally:
        reopened.close()


# --- 2. Progressive L1/L2/L3 skill registry & provenance -------------------


def test_real_know_how_l1_index_is_much_smaller_than_full_l2_bodies():
    registry = SkillRegistry()
    view, preloaded = registry.build_run_view()
    assert preloaded == []
    assert {"verify-analysis-outputs", "verify-research-claims"} <= view.documents.keys()
    l1 = view.format_l1_index()
    full_l2_chars = sum(
        len(str(doc.get("content_without_metadata") or doc.get("content") or "")) for doc in view.documents.values()
    )
    assert len(l1) < full_l2_chars
    assert all(len(line) < 240 for line in l1.splitlines())

    # The compact category list hides the two cross-domain review descriptions.
    # Search suggestions should resolve through the live catalog without preloading a body.
    delivered = []
    prompt = build_system_prompt(skill_view=view, skill_deliveries=delivered)
    for phrase, expected in (
        ("verifying analysis outputs", "verify-analysis-outputs"),
        ("checking research claims", "verify-research-claims"),
    ):
        assert phrase in prompt
        assert view.search(phrase, limit=1)[0]["id"] == expected
    assert delivered == []
    assert "inspect required inputs before lookup" in prompt
    selected = build_system_prompt(skill_view=view, preloaded_skills=[view.documents["verify-analysis-outputs"]])
    assert "When asked to audit existing work" not in selected
    assert "inspect required inputs before lookup" not in selected

    matches = view.search("verify-research-claims", limit=3)
    assert matches and matches[0]["id"] == "verify-research-claims"

    l2_text, prov_doc = view.read("verify-research-claims")
    assert "Skill:" in l2_text and prov_doc is not None

    tracker = RunProvenanceTracker(environment={"python": "3.11"})
    tracker.bind_run("run-sk")
    tracker.record_loaded_skills([prov_doc], view.documents, view.know_how_dir)
    snap = tracker.snapshot()
    assert snap["retrieval"]["status"] == "known"
    assert snap["retrieval"]["skills"][0]["id"] == "verify-research-claims"
    assert "document_sha256" in snap["retrieval"]["skills"][0]


def test_skill_registry_l3_read_isolation_and_path_traversal_blocked(tmp_path: Path):
    bundle = tmp_path / "cat" / "demo-skill"
    (bundle / "references").mkdir(parents=True)
    (bundle / "SKILL.md").write_text("# Demo Skill\n\n## Overview\nDemo workflow.\n", encoding="utf-8")
    (bundle / "references" / "notes.md").write_text("Important L3 caveat: k < 10.", encoding="utf-8")
    (bundle / "references" / "bin.dat").write_bytes(b"\x00\x01\x02\x03")
    outside = tmp_path / "secret.txt"
    outside.write_text("TOP_SECRET", encoding="utf-8")
    symlink_ref = bundle / "references" / "escape.md"
    symlink_ref.symlink_to(outside)

    registry = SkillRegistry(know_how_dir=str(tmp_path))
    # Disabled filter does not mutate base registry
    filtered_view, _ = registry.build_run_view({"disabled_builtin_skill_ids": ["demo-skill"]})
    assert "demo-skill" not in filtered_view.documents
    full_view, _ = registry.build_run_view()
    assert "demo-skill" in full_view.documents

    # Custom skill preload + provenance
    custom_view, preloaded = registry.build_run_view(
        {
            "custom_skills": [
                {"id": "custom:lab-sop", "name": "Lab SOP", "description": "Internal SOP", "content": "Follow SOP-1."}
            ]
        }
    )
    assert len(preloaded) == 1 and preloaded[0]["id"] == "custom:lab-sop"
    tracker = RunProvenanceTracker(environment={})
    tracker.bind_run("run-cust")
    tracker.record_loaded_skills(preloaded, custom_view.documents, custom_view.know_how_dir)
    assert tracker.snapshot()["retrieval"]["skills"][0]["source_status"] == "custom"

    # L3 valid read
    l3_ok, prov = full_view.read("demo-skill", resource_path="references/notes.md")
    assert "Important L3 caveat" in l3_ok and prov is not None

    # L3 blocked cases
    for bad in ("../secret.txt", "../../secret.txt", "/etc/passwd", "references/escape.md"):
        msg, p = full_view.read("demo-skill", resource_path=bad)
        assert msg.startswith("ERROR:") and p is None
    bin_msg, bin_p = full_view.read("demo-skill", resource_path="references/bin.dat")
    assert "binary" in bin_msg.lower() and bin_p is None

    # Unverified on-disk doc with tampered content is NOT silently trusted in provenance
    tracker.bind_run("run-tamper")
    tracker.record_loaded_skills(
        [{"id": "demo-skill", "name": "Demo Skill", "content": "TAMPERED", "metadata": {}}],
        full_view.documents,
        full_view.know_how_dir,
        replace=True,
    )
    assert tracker.snapshot()["retrieval"]["skills"] == []


# --- 3. Native core tools --------------------------------------------------


def test_execute_code_streaming_uncertain_failure_and_plan_mode_gate(tmp_path: Path):
    exec_client = _FakeStreamingExecutor(
        outcomes=[
            [
                {"type": "execution_started", "content": "print(1)", "metadata": {"run_id": "run-test"}},
                {"type": "execution_stdout", "content": "1\n", "metadata": {"run_id": "run-test"}},
                {
                    "type": "execution_completed",
                    "metadata": {"run_id": "run-test", "exit_code": 0, "timed_out": False, "cancelled": False},
                },
            ],
            HTTPError("http://exec/execute", 400, "Bad Request", {}, None),
            [
                {"type": "execution_started", "content": "x", "metadata": {"run_id": "run-test"}},
                # Missing terminal event triggers fail-closed latch
            ],
        ]
    )
    ctx, events = _make_tool_ctx(tmp_path, executor_client=exec_client, execution_mode="plan")
    tools = {t.name: t for t in build_core_tools(ctx)}

    # Heavy write blocked in plan mode before approval
    gate_msg = tools["execute_code"].invoke({"code": "df.to_csv('out.csv')", "language": "python"})
    assert gate_msg.startswith("PLAN_MODE_GATE")
    assert exec_client.calls == []

    # Read-only inspection succeeds in plan mode and forwards tenant_uid/env_id
    out = tools["execute_code"].invoke({"code": "print(1)", "language": "python"})
    assert "1" in out
    assert exec_client.calls[0]["tenant_uid"] == 1001
    assert exec_client.calls[0]["env_id"] == "proj-1"
    assert any(e["type"] == "execution_completed" and e["metadata"]["ok"] is True for e in events)

    # Approve plan -> heavy write allowed (next hits HTTP 400 rejection before start)
    ctx.plan_approved_in_run = True
    rej = tools["execute_code"].invoke({"code": "df.to_csv('out.csv')", "language": "python"})
    assert "rejected" in rej.lower()
    assert not ctx.execution_blocked

    # Missing terminal event latches fail-closed and blocks retry
    uncertain = tools["execute_code"].invoke({"code": "print('risky')", "language": "python"})
    assert "without a confirmed terminal result" in uncertain
    assert ctx.execution_blocked and ctx.terminate_run
    blocked = tools["execute_code"].invoke({"code": "print('retry')", "language": "python"})
    assert "no retry was started" in blocked
    assert len(exec_client.calls) == 3  # no 4th call!


def test_streamed_start_without_executor_identity_cannot_prove_execution(tmp_path: Path):
    client = _FakeStreamingExecutor(
        [
            [
                {"type": "execution_started", "content": "print(1)", "metadata": {}},
                {
                    "type": "execution_completed",
                    "metadata": {"run_id": "run-test", "exit_code": 0, "timed_out": False, "cancelled": False},
                },
            ]
        ]
    )
    ctx, events = _make_tool_ctx(tmp_path, executor_client=client)
    execute = next(tool for tool in build_core_tools(ctx) if tool.name == "execute_code")
    execute.invoke({"code": "print(1)", "language": "python"})
    start = next(e["metadata"] for e in events if e["type"] == "execution_started")
    assert start["run_id"] == ctx.run_id
    assert start["unverified_run_id"] is True


def test_package_install_validation_and_hitl_approval_flows(tmp_path: Path):
    # Validation rejections
    for bad in (
        {"ecosystem": "python", "packages": ["scipy; rm -rf /"]},
        {"ecosystem": "python", "packages": ["--index-url=http://evil"]},
        {"ecosystem": "python", "packages": ["numpy"], "source": "cran"},
        {"ecosystem": "r", "packages": ["bad_pkg!"]},
        {"ecosystem": "python", "packages": [f"pkg{i}" for i in range(21)]},
    ):
        with pytest.raises(ValueError):
            validate_package_install_request(**bad)

    # Approve path invokes install_project_packages + refresh callback
    exec_client = _FakeStreamingExecutor([])
    refreshed: list[str | None] = []
    ctx, events = _make_tool_ctx(tmp_path, executor_client=exec_client)
    ctx.on_project_env_changed = refreshed.append
    tools = {t.name: t for t in build_core_tools(ctx)}

    def _approve_when_ready():
        for _ in range(100):
            pid = ctx.plan_approval_gate.pending_approval_id()
            if pid:
                ctx.plan_approval_gate.resolve(pid, "approve")
                return
            time.sleep(0.01)

    t = threading.Thread(target=_approve_when_ready, daemon=True)
    t.start()
    result = tools["request_package_install"].invoke(
        {"ecosystem": "python", "packages": ["lifelines>=0.29"], "source": "pypi", "reason": "KM survival"}
    )
    t.join(timeout=2)
    assert "PACKAGE_INSTALL_SUCCEEDED" in result
    assert len(exec_client.installed) == 1
    assert refreshed == ["proj-1"]
    phases = [e.get("metadata", {}).get("phase") for e in events]
    assert "plan_approval_requested" in phases
    assert "package_install_started" in phases
    assert "package_install_completed" in phases

    # Reject path MUST NOT install packages
    exec_client2 = _FakeStreamingExecutor([])
    ctx2, events2 = _make_tool_ctx(tmp_path, executor_client=exec_client2)
    tools2 = {t.name: t for t in build_core_tools(ctx2)}

    def _reject_when_ready():
        for _ in range(100):
            pid = ctx2.plan_approval_gate.pending_approval_id()
            if pid:
                ctx2.plan_approval_gate.resolve(pid, "reject", feedback="Not needed")
                return
            time.sleep(0.01)

    t2 = threading.Thread(target=_reject_when_ready, daemon=True)
    t2.start()
    rej_result = tools2["request_package_install"].invoke(
        {"ecosystem": "r", "packages": ["DESeq2"], "source": "bioconductor"}
    )
    t2.join(timeout=2)
    assert rej_result.startswith("REJECTED:")
    assert exec_client2.installed == []
    assert ctx2.plan_rejected and ctx2.terminate_run
    assert any(e.get("metadata", {}).get("phase") == "plan_rejected_terminated" for e in events2)


def test_todo_write_and_exit_plan_mode(tmp_path: Path):
    ctx, events = _make_tool_ctx(tmp_path)
    tools = {t.name: t for t in build_core_tools(ctx)}
    res = tools["todo_write"].invoke({"mode": "create", "steps": [{"title": "Load CSV", "status": "pending"}]})
    assert json.loads(res)["todo_count"] == 1
    tools["todo_write"].invoke({"mode": "update_step", "step_num": 1, "status": "completed"})
    assert ctx.todo_steps[0]["status"] == "completed"
    tools["exit_plan_mode"].invoke({"approval_id": "ap-1"})
    assert [e["type"] for e in events] == ["todo_write", "todo_write", "exit_plan_mode"]


def test_plan_approval_cancel_and_timeout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    ctx, _ = _make_tool_ctx(tmp_path)
    tools = {t.name: t for t in build_core_tools(ctx)}

    def _cancel():
        for _ in range(100):
            if ctx.plan_approval_gate.pending_approval_id():
                ctx.cancel_event.set()
                ctx.plan_approval_gate.cancel()
                return
            time.sleep(0.01)

    t = threading.Thread(target=_cancel, daemon=True)
    t.start()
    with pytest.raises(RunCancelledSignal):
        tools["enter_plan_mode"].invoke({"summary": "Plan?", "steps": [{"title": "Step 1"}]})
    t.join(timeout=2)

    monkeypatch.setenv("BIOMNI_PLAN_APPROVAL_TIMEOUT_SECONDS", "0.05")
    ctx2, events2 = _make_tool_ctx(tmp_path)
    tools2 = {t.name: t for t in build_core_tools(ctx2)}
    out = tools2["enter_plan_mode"].invoke({"summary": "Plan?", "steps": [{"title": "Step 1"}]})
    assert "APPROVAL_TIMEOUT" in out
    assert ctx2.terminate_run
    assert any(e.get("metadata", {}).get("error_code") == "plan_approval_timeout" for e in events2)


# --- 4. MCP direct tool binding --------------------------------------------


def test_mcp_direct_binding_and_graceful_missing_dep():
    spec = McpServerSpec(
        name="chem-srv",
        command=("python", "server.py"),
        allowed_tools=("lookup_compound",),
        description="Read-only chem server",
    )
    events: list[dict[str, Any]] = []
    tools, warnings = build_mcp_tools(
        registry={"chem-srv": spec},
        emit_event=events.append,
        list_tools_fn=lambda _s: {
            "tools": [
                {
                    "name": "lookup_compound",
                    "description": "Lookup compound by name",
                    "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
                },
                {"name": "forbidden_tool", "description": "Should not bind"},
            ]
        },
        call_tool_fn=lambda s, name, args: {"server": s.name, "tool": name, "data": args},
    )
    assert warnings == []
    assert [t.name for t in tools] == ["mcp__chem-srv__lookup_compound"]
    out = tools[0].invoke({"name": "aspirin"})
    assert "aspirin" in out
    assert [e["type"] for e in events] == ["tool_call_started", "tool_result"]
    assert len(_sanitize_tool_name("a" * 40, "b" * 40)) == 64

    # Missing mcp package fails gracefully with warning
    def _raise_import(_s):
        raise ImportError("No module named 'mcp'")

    tools2, warnings2 = build_mcp_tools(registry={"chem-srv": spec}, list_tools_fn=_raise_import)
    assert tools2 == [] and warnings2 and "not installed" in warnings2[0]


# --- 5. End-to-end engine, adapter, compaction, and runtime HTTP wiring ----


def test_large_search_keeps_ranked_ids_after_the_model_reads_a_match():
    matches = [{"id": sid, "description": "description" * 100} for sid in ("first", "second")]
    search = ToolMessage(name="search_skills", content=json.dumps({"matches": matches}), tool_call_id="search")
    request = AIMessage(content="", tool_calls=[{"name": "read_skill", "args": {"skill_id": "second"}, "id": "r"}])
    read = ToolMessage(name="read_skill", content="guide", tool_call_id="r")
    # Allow the model to see all matches before narrowing them. Parallel tools share one turn.
    assert compact_tool_messages([search]) == [search]
    assert compact_tool_messages([request, search, read])[1] == search
    failed = read.model_copy(update={"status": "error"})
    assert compact_tool_messages([search, request, failed])[0] == search
    other = AIMessage(content="", tool_calls=[{"name": "read_skill", "args": {"skill_id": "other"}, "id": "r"}])
    assert compact_tool_messages([search, other, read])[0] == search
    reduced = compact_tool_messages([search, request, read])
    assert reduced[1:] == [request, read]
    assert reduced[0].tool_call_id == "search"
    assert json.loads(reduced[0].content)["matched_ids"] == ["first", "second"]
    assert len(reduced[0].content) < len(search.content) // 10
    assert json.loads(search.content)["matches"] == matches


def test_engine_streams_deltas_tools_usage_and_compacts_old_outputs(tmp_path: Path):
    big_output = "A" * 2000
    compacted = compact_tool_messages(
        [
            HumanMessage(content="go"),
            AIMessage(content="", tool_calls=[{"id": "c1", "name": "execute_code", "args": {}}]),
            ToolMessage(content=big_output, tool_call_id="c1", name="execute_code"),
            ToolMessage(content="recent1", tool_call_id="c2", name="execute_code"),
            ToolMessage(content="recent2", tool_call_id="c3", name="execute_code"),
            ToolMessage(content="recent3", tool_call_id="c4", name="execute_code"),
        ],
        keep_recent=3,
        max_chars=1200,
    )
    assert "earlier tool output compacted" in compacted[2].content
    assert compacted[2].tool_call_id == "c1"
    assert compacted[3].content == "recent1"
    assert (
        extract_text_content([{"type": "text", "text": "hello "}, {"type": "output_text", "text": "world"}])
        == "hello world"
    )

    # Full multi-turn streaming run through NativeAgentAdapter
    exec_client = _FakeStreamingExecutor(
        [
            [
                {"type": "execution_started", "content": "print(42)", "metadata": {"run_id": "run-e2e"}},
                {"type": "execution_stdout", "content": "42\n", "metadata": {"run_id": "run-e2e"}},
                {
                    "type": "execution_completed",
                    "metadata": {"run_id": "run-e2e", "exit_code": 0, "timed_out": False, "cancelled": False},
                },
            ]
        ]
    )
    fake_llm = _FakeChatModel(
        turns=[
            [
                AIMessageChunk(
                    content="",
                    tool_calls=[
                        {"name": "execute_code", "args": {"code": "print(42)", "language": "python"}, "id": "call_1"}
                    ],
                    usage_metadata={"input_tokens": 120, "output_tokens": 25, "total_tokens": 145},
                )
            ],
            [
                AIMessageChunk(content="The answer "),
                AIMessageChunk(
                    content="is 42.",
                    usage_metadata={"input_tokens": 150, "output_tokens": 10, "total_tokens": 160},
                ),
            ],
        ]
    )
    # Create an output artifact in workspace before finishing? Simulate executor creating it during run:
    orig_stream = exec_client.stream_execute

    def _stream_with_artifact(**kwargs: Any):
        (tmp_path / "result.csv").write_text("value\n42\n", encoding="utf-8")
        yield from orig_stream(**kwargs)

    exec_client.stream_execute = _stream_with_artifact  # type: ignore[method-assign]

    tracker = RunProvenanceTracker(environment={"python": "3.11"})
    tracker.bind_run("run-e2e")
    adapter = NativeAgentAdapter(
        session_id="sess-e2e",
        run_id="run-e2e",
        workspace_path=str(tmp_path),
        llm_factory=lambda: fake_llm,
        executor_client=exec_client,
        mcp_tools_builder=lambda **_kw: ([], []),
    )
    adapter._runtime_provenance_tracker = tracker

    events = list(
        adapter.stream_message(
            "Compute 42",
            task_context={
                "user_preferences": {"preferred_language": "python", "plot_format": "svg"},
                "custom_instructions": [{"title": "Style", "content": "Be concise."}],
                "recalled_memories": [{"memory_type": "semantic", "confidence": "high", "statement": "Cohort N=6."}],
            },
        )
    )
    adapter.close()

    # Check system prompt is XML-free and includes task_context
    sys_msg = fake_llm.recorded_inputs[0][0].content
    assert "<execute>" not in sys_msg and "<solution>" not in sys_msg and "<tool_call>" not in sys_msg
    assert "Cohort N=6." in sys_msg and "Be concise." in sys_msg and "SVG" in sys_msg

    # Check core tool binding count (7 core tools)
    assert len(fake_llm.bound_tools) == 7

    types = [e.type for e in events]
    assert "execution_completed" in types
    assert "assistant_delta" in types
    assert "final_answer" in types
    assert "artifact_created" in types
    assert types[-1] == "done"

    final_evt = next(e for e in events if e.type == "final_answer")
    assert final_evt.content == "The answer is 42."
    done_evt = events[-1]
    assert done_evt.metadata["ok"] is True
    assert done_evt.metadata["usage"]["generate_calls"] == 2
    assert done_evt.metadata["usage"]["input_tokens"] == 270
    assert done_evt.metadata["usage"]["output_tokens"] == 35
    assert done_evt.metadata["usage"]["total_tokens"] == 305
    assert tracker.snapshot()["retrieval"]["status"] == "known"


def test_adapter_retry_workspace_is_scoped_to_the_bound_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    retry = tmp_path / ".scratch" / "retry-new"
    retry.mkdir(parents=True)
    (retry / "input.csv").write_text("input")
    draft = tmp_path / "draft.csv"
    draft.write_text("old")
    calls = []

    def stream(*, ctx, system_prompt, **kwargs):
        calls.append(ctx.workspace_path)
        if ctx.run_id == "new":
            assert "draft.csv" not in system_prompt
            draft.write_text("concurrent change")
            (retry / "result.csv").write_text("result")
            (retry / "__pycache__").mkdir(exist_ok=True)
            (retry / "__pycache__" / "summary.cpython-311.pyc").write_bytes(b"cache")
        yield {"type": "final_answer", "content": "done"}

    monkeypatch.setattr("services.agent_runtime.app.native_agent.adapter.stream_native_agent_events", stream)
    adapter = NativeAgentAdapter(
        session_id="session",
        workspace_path=str(tmp_path),
        llm_factory=lambda: _FakeChatModel([]),
        mcp_tools_builder=lambda **kwargs: ([], []),
    )
    context = {"retry_run_id": "old"}
    try:
        adapter.bind_run("missing")
        failed = list(adapter.stream_message("retry", task_context=context))
        assert failed[-1].metadata["ok"] is False
        assert not calls

        adapter.bind_run("new")
        events = list(adapter.stream_message("retry", task_context=context))
        assert events[-1].metadata["ok"] is True
        artifacts = [(e.run_id, e.metadata["path"]) for e in events if e.type == "artifact_created"]
        assert artifacts == [("new", "result.csv")]
        assert adapter.workspace_path == str(tmp_path)

        resumed = list(adapter.stream_message("resume", task_context={**context, "resumed_from_checkpoint": True}))
        assert resumed[-1].metadata["ok"] is True
        adapter.bind_run("ordinary")
        ordinary = list(adapter.stream_message("continue"))
        assert ordinary[-1].metadata["ok"] is True
        assert calls == [str(retry), str(retry), str(tmp_path)]
    finally:
        adapter.close()


@pytest.mark.parametrize("resource", [False, True])
def test_skill_receipts_cover_only_text_reaching_the_model(tmp_path: Path, resource: bool):
    body = "左" * 1600 + "UNSEEN-MIDDLE" + "右" * 1800
    bundle = tmp_path / "notes"
    (bundle / "references").mkdir(parents=True)
    (bundle / "SKILL.md").write_text(body, encoding="utf-8")
    (bundle / "references/table.md").write_text(body, encoding="utf-8")
    args = {"skill_id": "notes"}
    if resource:
        args["resource_path"] = "references/table.md"
    calls = [{"id": "first", "name": "read_skill", "args": args}]
    calls.extend({"id": f"lookup{i}", "name": "search_skills", "args": {"query": "notes"}} for i in range(3))
    model = _FakeChatModel(
        [
            AIMessage(content="", tool_calls=calls),
            AIMessage(content="", tool_calls=[{"id": "second", "name": "read_skill", "args": args}]),
            AIMessage(content="", tool_calls=[{"id": "over-budget", "name": "read_skill", "args": args}]),
        ]
    )
    tracker = RunProvenanceTracker(environment={})
    tracker.bind_run("run-test")
    tracker.record_loaded_skills([], {}, tmp_path, replace=True)
    ctx, _ = _make_tool_ctx(tmp_path, skill_registry=SkillRegistry(know_how_dir=str(tmp_path)), tracker=tracker)
    saver = SqliteCheckpointSaver(":memory:")
    try:
        events = list(
            stream_native_agent_events(
                llm=model,
                tools=build_core_tools(ctx),
                system_prompt="sys",
                user_message="verify",
                history=None,
                ctx=ctx,
                checkpointer=saver,
                max_generate_calls=3,
            )
        )
    finally:
        saver.close()
    assert any(e["metadata"].get("error_code") == "agent_iteration_limit" for e in events)
    first_input = next(m for m in model.recorded_inputs[1] if isinstance(m, ToolMessage))
    assert "UNSEEN-MIDDLE" not in first_input.content
    fragment = "".join(ch for ch in first_input.content if ch in "左右")
    assert "左" in fragment and "右" in fragment
    reads = tracker.snapshot()["retrieval"]["skills"]
    assert [read["tool_call_id"] for read in reads] == ["first", "second"]
    assert reads[0]["truncated"] and not reads[1]["truncated"]
    assert reads[0]["delivered_sha256"] == hashlib.sha256(fragment.encode()).hexdigest()
    assert reads[1]["delivered_sha256"] == hashlib.sha256(body.encode()).hexdigest()
    assert all(read["content_sha256"] == reads[1]["delivered_sha256"] for read in reads)
    if resource:
        assert reads[0]["resource_sha256"] == reads[1]["resource_sha256"] == reads[0]["content_sha256"]


def test_engine_enforces_max_generate_calls_budget(tmp_path: Path):
    fake_llm = _FakeChatModel(
        turns=[
            AIMessage(content="", tool_calls=[{"name": "search_skills", "args": {"query": "rna"}, "id": "c1"}]),
            AIMessage(content="", tool_calls=[{"name": "search_skills", "args": {"query": "de"}, "id": "c2"}]),
        ]
    )
    ctx, _ = _make_tool_ctx(tmp_path)
    tools = build_core_tools(ctx)
    saver = SqliteCheckpointSaver(":memory:")
    events = list(
        stream_native_agent_events(
            llm=fake_llm,
            tools=tools,
            system_prompt="sys",
            user_message="loop",
            history=None,
            ctx=ctx,
            checkpointer=saver,
            max_generate_calls=2,
        )
    )
    saver.close()
    assert any(e["type"] == "error" and e["metadata"].get("error_code") == "agent_iteration_limit" for e in events)


def test_runtime_http_wiring_preserves_native_provenance(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    fake_llm = _FakeChatModel(
        turns=[
            AIMessage(
                content="Direct answer.", usage_metadata={"input_tokens": 50, "output_tokens": 5, "total_tokens": 55}
            )
        ]
    )

    def make_adapter(*, session_id: str, run_id: str | None = None, workspace_path: str | None = None):
        adapter = NativeAgentAdapter(
            session_id=session_id,
            run_id=run_id,
            workspace_path=str(tmp_path),
            llm_factory=lambda: fake_llm,
            mcp_tools_builder=lambda **_kw: ([], []),
        )
        adapter._runtime_provenance_tracker = RunProvenanceTracker(environment={"python": "3.11"})
        return adapter

    app = create_runtime_app(adapter_factory=make_adapter)
    client = TestClient(app)
    sid = client.post("/sessions", json={"session_id": "s-nat", "workspace_path": str(tmp_path)}).json()["session_id"]
    resp = client.post(f"/sessions/{sid}/messages/stream", json={"message": "Hello", "run_id": "r-nat"})
    assert resp.status_code == 200
    events = _parse_sse_events(resp.text)
    prov = next(e for e in events if e["type"] == "trace" and e["metadata"].get("phase") == "runtime_provenance")
    assert prov["metadata"]["provenance"]["retrieval"]["status"] == "known"
    done = next(e for e in events if e["type"] == "done")
    assert done["metadata"]["ok"] is True
    assert done["metadata"]["usage"]["total_tokens"] == 55


def test_compact_prompt_preserves_analysis_context_and_tool_access(tmp_path: Path):
    ctx, _ = _make_tool_ctx(tmp_path)
    tools = {tool.name: tool for tool in build_core_tools(ctx)}
    assert set(tools) == {
        "execute_code",
        "todo_write",
        "enter_plan_mode",
        "exit_plan_mode",
        "request_package_install",
        "search_skills",
        "read_skill",
    }
    prompt = build_system_prompt(skill_view=ctx.skill_view, files=["uploads/data.csv"])
    schemas = [convert_to_openai_tool(tool) for tool in tools.values()]
    # Regression budget for default instructions and schemas, independent of user data.
    assert len(prompt) + len(json.dumps(schemas, separators=(",", ":"), ensure_ascii=False)) < 8000
    query = {"query": "survival", "limit": 2}
    matches = json.loads(tools["search_skills"].invoke(query))["matches"]
    assert matches and matches == ctx.skill_view.search(**query)

    context = {
        "inputs": [{"path": "uploads/data.csv", "sha256": "a" * 64}],
        "confirmed_design": {"pairing": "subject"},
        "input_validation": {"warnings": ["check batch"]},
    }
    prompt = build_system_prompt(
        skill_view=ctx.skill_view,
        task_context={**context, "project_id": "internal-id", "tenant_uid": 234, "env_id": "env"},
    )
    assert json.loads(prompt.split("[Recorded Task Context]\n")[1].splitlines()[0]) == context


def test_system_prompt_contains_no_xml_protocol_tags():
    registry = SkillRegistry()
    view, _ = registry.build_run_view()
    prompt = build_system_prompt(skill_view=view, execution_mode="plan", files=["uploads/a.csv"])
    for tag in ("<execute>", "</execute>", "<solution>", "</solution>", "<tool_call>", "</tool_call>"):
        assert tag not in prompt


def test_self_healing_recovery_stuck_guidance_and_token_usage_fallback(tmp_path: Path):
    exec_client = _FakeStreamingExecutor(
        [
            [
                {"type": "execution_started", "content": "bad()", "metadata": {"run_id": "run-heal"}},
                {
                    "type": "execution_stderr",
                    "content": "NameError: name 'bad' is not defined\n",
                    "metadata": {"run_id": "run-heal"},
                },
                {
                    "type": "execution_completed",
                    "metadata": {"run_id": "run-heal", "exit_code": 1, "timed_out": False, "cancelled": False},
                },
            ],
            [
                {"type": "execution_started", "content": "print('fixed')", "metadata": {"run_id": "run-heal"}},
                {"type": "execution_stdout", "content": "fixed\n", "metadata": {"run_id": "run-heal"}},
                {
                    "type": "execution_completed",
                    "metadata": {"run_id": "run-heal", "exit_code": 0, "timed_out": False, "cancelled": False},
                },
            ],
        ]
    )
    fake_llm = _FakeChatModel(
        turns=[
            AIMessage(
                content="",
                tool_calls=[{"name": "execute_code", "args": {"code": "bad()"}, "id": "c1"}],
                response_metadata={"token_usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}},
            ),
            AIMessage(
                content="",
                tool_calls=[{"name": "execute_code", "args": {"code": "print('fixed')"}, "id": "c2"}],
                response_metadata={"token_usage": {"prompt_tokens": 140, "completion_tokens": 15, "total_tokens": 155}},
            ),
            AIMessage(
                content="Recovered and printed fixed.",
                response_metadata={"token_usage": {"prompt_tokens": 160, "completion_tokens": 10, "total_tokens": 170}},
            ),
        ]
    )
    adapter = NativeAgentAdapter(
        session_id="sess-heal",
        run_id="run-heal",
        workspace_path=str(tmp_path),
        llm_factory=lambda: fake_llm,
        executor_client=exec_client,
        mcp_tools_builder=lambda **_kw: ([], []),
    )
    events = list(adapter.stream_message("Run and recover"))
    adapter.close()
    assert events[-1].type == "done"
    assert events[-1].metadata["ok"] is True
    assert events[-1].metadata["usage"] == {
        "generate_calls": 3,
        "input_tokens": 400,
        "output_tokens": 45,
        "total_tokens": 445,
        "last_input_tokens": 160,
        "token_usage_complete": True,
    }
    first_tool_msg = next(m for m in fake_llm.recorded_inputs[1] if isinstance(m, ToolMessage))
    assert first_tool_msg.status == "error"
    assert fake_llm.recorded_inputs[2][-1].status == "success"
    assert "Self-Healing Guidance" in first_tool_msg.content


def _execution_events(stdout="", **fields):
    receipt = {"run_id": "run", "exit_code": 0, "timed_out": False, "cancelled": False, **fields}
    return [
        {"type": "execution_started", "metadata": {"run_id": "run"}},
        {"type": "execution_stdout", "content": stdout, "metadata": {"run_id": "run"}},
        {"type": "execution_completed", "metadata": receipt},
    ]


def _native_sse(tmp_path, model, executor, message):
    def make_adapter(*, session_id, run_id=None, workspace_path=None):
        return NativeAgentAdapter(
            session_id=session_id,
            run_id=run_id,
            workspace_path=str(tmp_path),
            llm_factory=lambda: model,
            executor_client=executor,
            mcp_tools_builder=lambda **kwargs: ([], []),
        )

    with TestClient(create_runtime_app(adapter_factory=make_adapter)) as client:
        client.post("/sessions", json={"session_id": "session", "workspace_path": str(tmp_path)}).raise_for_status()
        response = client.post("/sessions/session/messages/stream", json={"message": message, "run_id": "run"})
        response.raise_for_status()
        events = _parse_sse_events(response.text)
    assert events[-1]["type"] == "done"
    return events


@pytest.mark.parametrize("failure", [{"timed_out": True}, {"cancelled": True}, {"exit_code": 1}])
@pytest.mark.parametrize("retry", [False, True])
def test_failed_execution_invalidates_precomputed_actions(tmp_path, failure, retry):
    executor = _FakeStreamingExecutor([_execution_events(**failure), *[_execution_events("ok") for _ in range(3)]])
    calls = [
        {"name": "execute_code", "args": {"code": "bad()"}, "id": "first"},
        {"name": "execute_code", "args": {"code": "print(1)"}, "id": "second"},
        {"name": "search_skills", "args": {"query": "notes"}, "id": "lookup"},
        {"name": "execute_code", "args": {"code": "print(2)"}, "id": "third"},
    ]
    turns = [AIMessage(content="", tool_calls=calls)]
    if retry:
        turns.append(
            AIMessage(content="", tool_calls=[{"name": "execute_code", "args": {"code": "fixed()"}, "id": "retry"}])
        )
    model = _FakeChatModel([*turns, AIMessage(content="Done")])
    events = _native_sse(tmp_path, model, executor, "Run the checks")
    done = events[-1]["metadata"]
    assert (done["ok"], done["self_heal_recovered"]) == (retry, retry)
    assert done["execution_failures"] == 1
    assert done["execution_count"] == (2 if retry else 1)
    assert [call["code"] for call in executor.calls] == (["bad()", "fixed()"] if retry else ["bad()"])
    results = [msg for msg in model.recorded_inputs[1] if isinstance(msg, ToolMessage)]
    assert [(msg.tool_call_id, msg.name) for msg in results] == [(call["id"], call["name"]) for call in calls]
    assert [msg.status for msg in results] == ["error", "error", "success", "error"]
    assert "Skipped" in results[1].content and "Skipped" in results[3].content


@pytest.mark.parametrize("answer", ["Saved results.csv", ""])
def test_empty_reply_after_file_delivery(tmp_path, answer):
    executor = _FakeStreamingExecutor([_execution_events("Verified results.csv")])
    model = _FakeChatModel(
        [
            AIMessage(content="", tool_calls=[{"name": "execute_code", "args": {"code": "save_csv()"}, "id": "save"}]),
            AIMessage(content=""),
            AIMessage(content=answer),
        ]
    )
    events = _native_sse(tmp_path, model, executor, "Save and verify the CSV")
    assert len(executor.calls) == 1
    assert len(model.recorded_inputs) == 3
    receipt, correction = model.recorded_inputs[2][-2:]
    assert receipt.status == "success" and "Verified results.csv" in receipt.content
    assert correction.type == "system"
    assert "verified filenames" in correction.content
    assert "do not repeat successful operations with side effects" in correction.content.lower()
    assert events[-1]["metadata"]["ok"] is bool(answer)
    assert [e["content"] for e in events if e["type"] == "final_answer"] == ([answer] if answer else [])
    if not answer:
        assert any(e["metadata"].get("error_code") == "empty_model_response" for e in events)


def test_real_stdio_mcp_discovery_and_direct_tool_call(tmp_path: Path):
    import sys

    from services.mcp_registry import _SESSION_POOL

    server_script = tmp_path / "echo_mcp.py"
    server_script.write_text(
        "import json, sys\n"
        "for line in sys.stdin:\n"
        "    req = json.loads(line)\n"
        "    mid = req.get('id')\n"
        "    method = req.get('method')\n"
        "    if method == 'initialize':\n"
        "        resp = {'jsonrpc': '2.0', 'id': mid, 'result': {'protocolVersion': '2024-11-05', 'capabilities': {'tools': {}}, 'serverInfo': {'name': 'echo', 'version': '1.0'}}}\n"
        "    elif method == 'notifications/initialized':\n"
        "        continue\n"
        "    elif method == 'tools/list':\n"
        "        resp = {'jsonrpc': '2.0', 'id': mid, 'result': {'tools': [\n"
        "            {'name': 'echo_gene', 'description': 'Echo gene symbol', 'inputSchema': {'type': 'object', 'properties': {'symbol': {'type': 'string'}}, 'required': ['symbol']}},\n"
        "            {'name': 'blocked_op', 'description': 'Must be filtered', 'inputSchema': {'type': 'object', 'properties': {}}}\n"
        "        ]}}\n"
        "    elif method == 'tools/call':\n"
        "        sym = req['params']['arguments']['symbol']\n"
        "        resp = {'jsonrpc': '2.0', 'id': mid, 'result': {'content': [{'type': 'text', 'text': f'GENE:{sym}'}]}}\n"
        "    else:\n"
        "        resp = {'jsonrpc': '2.0', 'id': mid, 'error': {'code': -32601, 'message': 'not found'}}\n"
        "    sys.stdout.write(json.dumps(resp) + '\\n')\n"
        "    sys.stdout.flush()\n",
        encoding="utf-8",
    )
    spec = McpServerSpec(
        name="echo-srv",
        command=(sys.executable, str(server_script)),
        allowed_tools=("echo_gene",),
        timeout_seconds=10.0,
    )
    try:
        tools, warnings = build_mcp_tools(registry={"echo-srv": spec})
        assert warnings == []
        assert [t.name for t in tools] == ["mcp__echo-srv__echo_gene"]
        out = tools[0].invoke({"symbol": "EGFR"})
        assert "GENE:EGFR" in out
    finally:
        _SESSION_POOL.close_all()


def test_default_adapter_factory_uses_native_engine_by_default(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from services.agent_runtime.app.main import _default_adapter_factory

    monkeypatch.delenv("BIOMNI_AGENT_ENGINE", raising=False)
    monkeypatch.setenv("BIOMNI_WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.delenv("BIOMNI_EXECUTOR_URL", raising=False)
    adapter = _default_adapter_factory(session_id="s-switch", run_id="r-switch", workspace_path=str(tmp_path))
    try:
        assert isinstance(adapter, NativeAgentAdapter)
        assert isinstance(adapter._runtime_provenance_tracker, RunProvenanceTracker)
    finally:
        adapter.close()


# --- 6. Review regression tests --------------------------------------------


def test_checkpointer_put_writes_preserves_writes_idx_map_and_positive_entries():
    saver = SqliteCheckpointSaver(":memory:")
    try:
        cfg = saver.put(
            {"configurable": {"thread_id": "t-w", "checkpoint_ns": ""}},
            {
                "v": 1,
                "id": "cp-1",
                "ts": "2026-01-01T00:00:00+00:00",
                "channel_values": {},
                "channel_versions": {},
                "versions_seen": {},
            },
            {},
            {},
        )
        saver.put_writes(cfg, [("ch", "first")], task_id="task-1")
        saver.put_writes(cfg, [("ch", "second")], task_id="task-1")
        saver.put_writes(cfg, [("__error__", "err-1")], task_id="task-1")
        saver.put_writes(cfg, [("__error__", "err-2")], task_id="task-1")
        rows = saver._conn.execute("SELECT idx, channel FROM checkpoint_writes ORDER BY idx").fetchall()
        assert rows == [(-1, "__error__"), (0, "ch")]
        tup = saver.get_tuple(cfg)
        assert tup is not None
        assert tup.pending_writes == [("task-1", "__error__", "err-2"), ("task-1", "ch", "first")]
    finally:
        saver.close()


@pytest.mark.parametrize(
    "metadata,complete",
    [
        ({"finish_reason": "length"}, False),
        ({"finish_reason": "content_filter"}, False),
        ({"finish_reason": "incomplete"}, False),
        ({"finish_reason": "failed"}, False),
        ({"status": "incomplete"}, False),
        ({"finish_reason": "stop"}, True),
        ({"finish_reason": "completed"}, True),
    ],
)
def test_native_stream_finish_reason_controls_final_answer(tmp_path: Path, metadata, complete):
    model = _FakeChatModel(
        [
            [
                AIMessageChunk(content="First result"),
                AIMessageChunk(content="", response_metadata=metadata),
            ]
        ]
    )
    adapter = NativeAgentAdapter(
        session_id="session",
        workspace_path=str(tmp_path),
        llm_factory=lambda: model,
        mcp_tools_builder=lambda **kwargs: ([], []),
    )
    try:
        events = list(adapter.stream_message("Report all results"))
    finally:
        adapter.close()
    assert events[-1].type == "done" and events[-1].metadata["ok"] is complete
    assert events[-1].metadata["usage"]["generate_calls"] == 1
    assert any(event.type == "final_answer" for event in events) is complete
    if not complete:
        (error,) = [event for event in events if event.type == "error"]
        assert error.metadata["error_code"] == "agent_response_protocol_error"


def test_truncated_tool_batch_never_reaches_executor(tmp_path: Path):
    executor = _FakeStreamingExecutor([])
    model = _FakeChatModel(
        [
            AIMessage(
                content="",
                tool_calls=[{"name": "execute_code", "args": {"code": "print(1)"}, "id": "c1"}],
                response_metadata={"finish_reason": "length"},
            )
        ]
    )
    adapter = NativeAgentAdapter(
        session_id="session",
        workspace_path=str(tmp_path),
        executor_client=executor,
        llm_factory=lambda: model,
        mcp_tools_builder=lambda **kwargs: ([], []),
    )
    try:
        events = list(adapter.stream_message("Run the calculation"))
    finally:
        adapter.close()
    assert not executor.calls
    assert not any(event.type in {"tool_call_started", "final_answer"} for event in events)
    assert events[-1].type == "done" and events[-1].metadata["ok"] is False


@pytest.mark.parametrize("action", ["approve", "edit_and_resume"])
def test_live_plan_edits_invalidate_precomputed_calls(tmp_path: Path, action: str):
    executor = _FakeStreamingExecutor(
        [
            [
                {"type": "execution_started", "content": "export_results()", "metadata": {"run_id": "run"}},
                {
                    "type": "execution_completed",
                    "metadata": {"run_id": "run", "exit_code": 0, "timed_out": False, "cancelled": False},
                },
            ]
        ]
    )
    model = _FakeChatModel(
        [
            AIMessage(
                content="",
                tool_calls=[
                    {"name": "enter_plan_mode", "args": {"summary": "Export results"}, "id": "plan"},
                    {"name": "execute_code", "args": {"code": "export_results()"}, "id": "export"},
                ],
            ),
            AIMessage(content="Done"),
        ]
    )
    adapter = NativeAgentAdapter(
        session_id="session",
        workspace_path=str(tmp_path),
        executor_client=executor,
        llm_factory=lambda: model,
        mcp_tools_builder=lambda **kwargs: ([], []),
    )
    try:
        adapter.bind_run("run")
        feedback = "Do not export results" if action == "edit_and_resume" else None
        for event in adapter.stream_message("Review before exporting", execution_mode="plan"):
            if event.type == "enter_plan_mode":
                receipt = adapter.decide_plan_approval("run", event.metadata["approval_id"], action, feedback=feedback)
                assert receipt["resumed"]
    finally:
        adapter.close()
    assert len(executor.calls) == (1 if action == "approve" else 0)
    results = [message for message in model.recorded_inputs[1] if isinstance(message, ToolMessage)]
    assert [message.tool_call_id for message in results] == ["plan", "export"]
    if feedback:
        assert feedback in results[0].content
        assert results[1].status == "error"


@pytest.mark.parametrize("name", ["enter_plan_mode", "request_package_install"])
def test_compaction_keeps_user_edits_in_approval_receipts(name: str):
    feedback = "USER_EDIT_AND_RESUME: Feedback: " + "a" * 650 + "Do not export results" + "b" * 650
    receipt = ToolMessage(content=feedback, name=name, tool_call_id="approval")
    later = [ToolMessage(content="ok", name="execute_code", tool_call_id=str(i)) for i in range(3)]
    assert compact_tool_messages([receipt, *later])[0].content == feedback


def test_engine_retries_invalid_tool_calls_and_fails_closed_on_empty_or_malformed(tmp_path: Path):
    # Case 1: malformed tool call recovered on retry
    recovered_llm = _FakeChatModel(
        turns=[
            AIMessage(
                content="",
                tool_calls=[],
                invalid_tool_calls=[{"name": "execute_code", "args": "{bad", "id": "b1", "error": "invalid json"}],
                usage_metadata={"input_tokens": 20, "output_tokens": 5, "total_tokens": 25},
            ),
            AIMessage(
                content="Recovered plain answer.",
                usage_metadata={"input_tokens": 30, "output_tokens": 5, "total_tokens": 35},
            ),
        ]
    )
    ctx, _ = _make_tool_ctx(tmp_path)
    saver = SqliteCheckpointSaver(":memory:")
    events = list(
        stream_native_agent_events(
            llm=recovered_llm,
            tools=build_core_tools(ctx),
            system_prompt="sys",
            user_message="hi",
            history=None,
            ctx=ctx,
            checkpointer=saver,
        )
    )
    assert any(e["type"] == "trace" and e["metadata"].get("phase") == "tool_call_retry" for e in events)
    assert any(e["type"] == "final_answer" and e["content"] == "Recovered plain answer." for e in events)
    assert not ctx.terminate_run

    # Case 2: persistently empty response fails closed with empty_model_response
    empty_llm = _FakeChatModel(turns=[AIMessage(content=""), AIMessage(content="")])
    ctx2, _ = _make_tool_ctx(tmp_path)
    events2 = list(
        stream_native_agent_events(
            llm=empty_llm,
            tools=build_core_tools(ctx2),
            system_prompt="sys",
            user_message="hi",
            history=None,
            ctx=ctx2,
            checkpointer=saver,
        )
    )
    assert any(e["type"] == "error" and e["metadata"].get("error_code") == "empty_model_response" for e in events2)
    assert ctx2.terminate_run
    saver.close()


def test_engine_early_close_cancels_suspended_plan_approval_and_pairs_tool_results(tmp_path: Path):
    plan_llm = _FakeChatModel(
        turns=[
            AIMessage(
                content="",
                tool_calls=[
                    {"name": "search_skills", "args": {"query": "survival"}, "id": "s-1"},
                    {
                        "name": "enter_plan_mode",
                        "args": {"summary": "Review?", "steps": [{"title": "S1"}]},
                        "id": "p-1",
                    },
                ],
            ),
            AIMessage(content="done"),
        ]
    )
    ctx, _ = _make_tool_ctx(tmp_path, execution_mode="plan")
    saver = SqliteCheckpointSaver(":memory:")
    gen = stream_native_agent_events(
        llm=plan_llm,
        tools=build_core_tools(ctx),
        system_prompt="sys",
        user_message="plan",
        history=None,
        ctx=ctx,
        checkpointer=saver,
    )
    seen: list[dict[str, Any]] = []
    for ev in gen:
        seen.append(ev)
        if ev["type"] == "enter_plan_mode":
            break
    gen.close()
    assert ctx.cancel_event.is_set()
    assert ctx.plan_approval_gate.pending_approval_id() is None
    # search_skills MUST have paired tool_call_started and tool_result sharing tool_call_id
    assert any(e["type"] == "tool_call_started" and e["metadata"].get("tool_call_id") == "s-1" for e in seen)
    assert any(
        e["type"] == "tool_result"
        and e["metadata"].get("tool_call_id") == "s-1"
        and e["metadata"].get("tool_name") == "search_skills"
        and e["metadata"].get("ok") is True
        for e in seen
    )
    saver.close()


@pytest.mark.parametrize("retire_action", ["reject", "release"])
def test_recovered_run_uses_only_the_durable_approval_history(tmp_path: Path, retire_action: str):
    """An API restart reuses the external run id, even if the old graph is still on disk."""
    model = _FakeChatModel(
        [
            AIMessage(
                content="",
                tool_calls=[
                    {"name": "enter_plan_mode", "args": {"summary": "Compute means", "steps": []}, "id": "p1"},
                    {"name": "execute_code", "args": {"code": "print('unexpected')"}, "id": "p2"},
                ],
            ),
            AIMessage(content="Recovered", usage_metadata={"input_tokens": 20, "output_tokens": 2, "total_tokens": 22}),
        ]
    )
    executor = _FakeStreamingExecutor([])
    adapter = NativeAgentAdapter(
        session_id="session",
        workspace_path=str(tmp_path),
        executor_client=executor,
        llm_factory=lambda: model,
        mcp_tools_builder=lambda **kwargs: ([], []),
    )
    try:
        adapter.bind_run("original-run")
        old_events = []
        for event in adapter.stream_message("First ask for approval", execution_mode="plan"):
            old_events.append(event)
            if event.type == "enter_plan_mode":
                approval_id = event.metadata["approval_id"]
                receipt = adapter.decide_plan_approval("original-run", approval_id, retire_action)
                assert receipt["accepted"] and not receipt["resumed"]
        assert not executor.calls
        assert old_events[-1].type == "done" and old_events[-1].metadata["ok"] is False
        if retire_action == "release":
            assert not old_events[-1].metadata.get("rejected")
            assert all(event.metadata.get("phase") != "plan_rejected_terminated" for event in old_events)

        adapter.bind_run("original-run")
        resumed = list(
            adapter.stream_message(
                "The plan has been approved. Compute means.",
                history=[{"role": "user", "content": "Prior turn"}, {"role": "assistant", "content": "Ready"}],
                task_context={"resumed_from_checkpoint": True, "approval_id": approval_id},
            )
        )
        assert resumed[-1].metadata["ok"] is True
        assert resumed[-1].metadata["usage"]["total_tokens"] == 22
        assert resumed[-1].metadata["usage"]["token_usage_complete"] is False
        assert len(model.recorded_inputs) == 2
        messages = model.recorded_inputs[-1]
        assert [message.type for message in messages] == ["system", "human", "ai", "human"]
        assert [message.content for message in messages[1:]] == [
            "Prior turn",
            "Ready",
            "The plan has been approved. Compute means.",
        ]
    finally:
        adapter.close()


@pytest.mark.parametrize("action,feedback", [("approve", None), ("edit_and_resume", "Round to three digits")])
def test_recovery_presents_the_native_approval_receipt_to_the_model(tmp_path: Path, action, feedback):
    model = _FakeChatModel([AIMessage(content="Recovered")])
    app = create_runtime_app(
        adapter_factory=lambda **kwargs: NativeAgentAdapter(
            **kwargs,
            llm_factory=lambda: model,
            mcp_tools_builder=lambda **kwargs: ([], []),
        )
    )
    checkpoint = {
        "message": "Ask me to approve first, then compute means.",
        "summary": "Compute the requested group means",
        "steps": [{"title": "Read the CSV"}, {"title": "Calculate the means"}],
        "workspace_path": str(tmp_path),
    }
    with TestClient(app) as client:
        response = client.post(
            "/sessions/session/runs/run/resume",
            json={"approval_id": "ap-probe", "action": action, "feedback": feedback, "checkpoint": checkpoint},
        )
    assert response.status_code == 200
    assert "enter_plan_mode" not in [e["type"] for e in _parse_sse_events(response.text)]
    (messages,) = model.recorded_inputs
    assert [message.type for message in messages] == ["system", "human", "ai", "tool"]
    assert checkpoint["summary"] not in messages[0].content
    assert messages[1].content.startswith(checkpoint["message"])
    (call,) = messages[2].tool_calls
    assert call["name"] == "enter_plan_mode"
    assert call["args"] == {"summary": checkpoint["summary"], "steps": checkpoint["steps"]}
    assert messages[3].name == call["name"] and messages[3].tool_call_id == call["id"]
    if feedback:
        assert messages[3].content.startswith("USER_EDIT_AND_RESUME:") and feedback in messages[3].content
    else:
        assert messages[3].content.startswith("PLAN_APPROVED:")


def test_usage_tracker_falls_back_when_usage_metadata_is_empty():
    from services.agent_runtime.app.native_agent.engine import RunUsageTracker

    msg = AIMessage(
        content="hi",
        response_metadata={"token_usage": {"prompt_tokens": 55, "completion_tokens": 11, "total_tokens": 66}},
    )
    msg.usage_metadata = {}
    tracker = RunUsageTracker()
    tracker.record(msg)
    assert tracker.to_dict() == {
        "generate_calls": 1,
        "input_tokens": 55,
        "output_tokens": 11,
        "total_tokens": 66,
        "last_input_tokens": 55,
        "token_usage_complete": True,
    }


def test_usage_tracker_retains_known_cost_after_a_missing_call():
    from services.agent_runtime.app.native_agent.engine import RunUsageTracker

    tracker = RunUsageTracker()
    assert tracker.to_dict()["token_usage_complete"] is False
    msg = AIMessage(content="ok", response_metadata={"usage": {"prompt_tokens": 15, "completion_tokens": 5}})
    tracker.record(msg)
    assert tracker.to_dict()["token_usage_complete"] is True
    tracker.record(AIMessage(content="unmetered"))
    tracker.record(msg)
    assert tracker.to_dict() == {
        "generate_calls": 3,
        "input_tokens": 30,
        "output_tokens": 10,
        "total_tokens": 40,
        "last_input_tokens": 15,
        "token_usage_complete": False,
    }


@pytest.mark.parametrize("bad_count", [None, True, -1, "11", 11.2, float("nan"), float("inf")])
def test_invalid_usage_cannot_crash_the_run_or_claim_full_coverage(bad_count):
    from services.agent_runtime.app.native_agent.engine import RunUsageTracker

    tracker = RunUsageTracker()
    tracker.record(
        AIMessage(content="ok", response_metadata={"token_usage": {"input_tokens": 9, "output_tokens": bad_count}})
    )
    receipt = tracker.to_dict()
    assert receipt["input_tokens"] == receipt["total_tokens"] == 9
    assert receipt["output_tokens"] == 0
    assert receipt["token_usage_complete"] is False


def test_provenance_tampered_doc_keeps_not_reported_status():
    tracker = RunProvenanceTracker(environment={})
    tracker.bind_run("r-tamper-2")
    tracker.record_loaded_skills(
        [{"id": "fake", "name": "Fake", "content": "TAMPERED", "metadata": {}}],
        {"fake": {"id": "fake", "name": "Fake", "content": "REAL", "metadata": {}}},
        "/tmp",
    )
    assert tracker.snapshot()["retrieval"]["status"] == "not_reported"


def test_tools_edge_cases_reused_approval_id_missing_env_sync_error_sci_fail_and_todo_invariant(tmp_path: Path):
    # 1. Reused approval_id gets uniquified so second checkpoint pauses cleanly
    ctx, _ = _make_tool_ctx(tmp_path, execution_mode="plan")
    tools = {t.name: t for t in build_core_tools(ctx)}

    def _resolve_twice():
        first_id = None
        for _ in range(100):
            pid = ctx.plan_approval_gate.pending_approval_id()
            if pid:
                first_id = pid
                ctx.plan_approval_gate.resolve(pid, "edit_and_resume", feedback="v1")
                break
            time.sleep(0.01)
        assert first_id and first_id.startswith("plan-check-1-")
        for _ in range(100):
            pid = ctx.plan_approval_gate.pending_approval_id()
            if pid and pid != first_id:
                ctx.plan_approval_gate.resolve(pid, "approve")
                return
            time.sleep(0.01)

    th = threading.Thread(target=_resolve_twice, daemon=True)
    th.start()
    r1 = tools["enter_plan_mode"].invoke(
        {"summary": "Plan v1", "approval_id": "plan-check-1", "steps": [{"title": "A"}]}
    )
    r2 = tools["enter_plan_mode"].invoke(
        {"summary": "Plan v2", "approval_id": "plan-check-1", "steps": [{"title": "B"}]}
    )
    th.join(timeout=2)
    assert r1.startswith("USER_EDIT_AND_RESUME:")
    assert r2.startswith("PLAN_APPROVED:")

    # 2. request_package_install fails fast when env_id is None (no HITL pause)
    ctx_no_env, events_no_env = _make_tool_ctx(tmp_path)
    ctx_no_env.env_id = None
    res_no_env = {t.name: t for t in build_core_tools(ctx_no_env)}["request_package_install"].invoke(
        {"ecosystem": "python", "packages": ["numpy"]}
    )
    assert res_no_env.startswith("ERROR:")
    assert events_no_env == []

    # 3. Sync executor scientific failure & OSError fail-closed latch
    class _SciAndBoomSync:
        def __init__(self):
            self.n = 0

        def execute(self, **kwargs):
            from types import SimpleNamespace

            self.n += 1
            if self.n == 1:
                return SimpleNamespace(
                    stdout="",
                    stderr="ValueError: Insufficient biological replication",
                    exit_code=1,
                    timed_out=False,
                    cancelled=False,
                    namespace_reset=False,
                    language="python",
                    profile_id="python-general",
                )
            raise OSError("socket reset")

    sync_exec = _SciAndBoomSync()
    ctx_sync, events_sync = _make_tool_ctx(tmp_path, executor_client=sync_exec)
    sync_tools = {t.name: t for t in build_core_tools(ctx_sync)}
    sci_out = sync_tools["execute_code"].invoke({"code": "fit()"})
    assert "SCIENTIFIC STRATEGY FAILURE" in sci_out
    assert any(e["type"] == "execution_stderr" for e in events_sync)
    boom_out = sync_tools["execute_code"].invoke({"code": "next_call()"})
    assert "without a confirmed terminal result" in boom_out
    assert ctx_sync.execution_blocked and ctx_sync.terminate_run

    # 4. todo_write enforces single in_progress invariant & warns on out-of-range step_num
    todo_res = sync_tools["todo_write"].invoke(
        {
            "mode": "create",
            "steps": [
                {"title": "S1", "status": "in_progress"},
                {"title": "S2", "status": "in_progress"},
            ],
        }
    )
    assert json.loads(todo_res)["todo_count"] == 2
    assert [s["status"] for s in ctx_sync.todo_steps] == ["in_progress", "pending"]
    sync_tools["todo_write"].invoke({"mode": "update_step", "step_num": 2, "status": "in_progress"})
    assert [s["status"] for s in ctx_sync.todo_steps] == ["pending", "in_progress"]
    warn_res = json.loads(
        sync_tools["todo_write"].invoke({"mode": "update_step", "step_num": 9, "status": "completed"})
    )
    assert "warning" in warn_res


def test_mcp_collision_free_names_required_validation_and_is_error_handling():
    spec = McpServerSpec(name="very-long-server-name-1234567890", command=("x",))
    events: list[dict[str, Any]] = []
    tools, warnings = build_mcp_tools(
        registry={"s": spec},
        emit_event=events.append,
        list_tools_fn=lambda _s: {
            "tools": [
                {
                    "name": "query_genomic_annotations_for_cohort_alpha",
                    "description": "alpha",
                    "inputSchema": {"type": "object", "properties": {"gene": {"type": "string"}}, "required": ["gene"]},
                },
                {
                    "name": "query_genomic_annotations_for_cohort_beta",
                    "description": "beta",
                    "inputSchema": {"type": "object", "properties": {"gene": {"type": "string"}}, "required": ["gene"]},
                },
            ]
        },
        call_tool_fn=lambda s, n, a: {
            "server": s.name,
            "tool": n,
            "result": {"isError": True, "content": [{"type": "text", "text": "remote failure"}]},
        },
    )
    assert warnings == []
    assert len(tools) == 2
    assert tools[0].name != tools[1].name
    assert all(len(t.name) <= 64 for t in tools)

    missing_out = tools[0].invoke({})
    assert missing_out.startswith("ERROR:") and "missing required argument" in missing_out
    assert events[-1]["metadata"]["ok"] is False
    assert events[-1]["metadata"]["tool_call_id"] == events[-2]["metadata"]["tool_call_id"]

    err_out = tools[0].invoke({"gene": "TP53"})
    assert err_out.startswith("ERROR:") and "returned an error" in err_out
    assert events[-1]["metadata"]["ok"] is False


def test_runtime_delete_session_closes_adapter_and_prompts_hide_resume_internals(tmp_path: Path):
    closed: list[str] = []

    class _ClosableAdapter(NativeAgentAdapter):
        def close(self) -> None:
            closed.append(self.session_id)
            super().close()

    fake_llm = _FakeChatModel(turns=[AIMessage(content="ok")])
    app = create_runtime_app(
        adapter_factory=lambda *, session_id, run_id=None, workspace_path=None: _ClosableAdapter(
            session_id=session_id,
            run_id=run_id,
            workspace_path=str(tmp_path),
            llm_factory=lambda: fake_llm,
            mcp_tools_builder=lambda **_kw: ([], []),
        )
    )
    client = TestClient(app)
    sid = client.post("/sessions", json={"session_id": "s-close", "workspace_path": str(tmp_path)}).json()["session_id"]
    resp = client.post(
        f"/sessions/{sid}/messages/stream",
        json={
            "message": "Hello",
            "run_id": "r-close",
            "task_context": {
                "modality_hint": "bulk_rna_seq",
                "resumed_from_checkpoint": True,
                "approval_id": "ap-internal",
                "approved_package_request": {"ecosystem": "python", "packages": ["numpy"]},
            },
        },
    )
    assert resp.status_code == 200
    sys_prompt = fake_llm.recorded_inputs[0][0].content
    assert "resumed_from_checkpoint" not in sys_prompt
    assert "approved_package_request" not in sys_prompt
    assert "ap-internal" not in sys_prompt
    assert "bulk_rna_seq" in sys_prompt

    del_resp = client.delete(f"/sessions/{sid}")
    assert del_resp.status_code == 204
    assert closed == ["s-close"]


def test_skill_registry_caps_large_l3_file_read(tmp_path: Path):
    bundle = tmp_path / "cat" / "big-skill"
    (bundle / "references").mkdir(parents=True)
    (bundle / "SKILL.md").write_text("# Big Skill\n\nBody.\n", encoding="utf-8")
    (bundle / "references" / "huge.txt").write_text("X" * 300_000, encoding="utf-8")
    registry = SkillRegistry(know_how_dir=str(tmp_path))
    view, _ = registry.build_run_view()
    text, prov = view.read("big-skill", resource_path="references/huge.txt")
    assert prov is not None
    assert "truncated" in text
    assert len(text) < 70_000


def test_runtime_resume_native_executes_approved_package_install_and_streams_events(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from services.agent_runtime.app import main as runtime_main

    monkeypatch.setenv("BIOMNI_AGENT_ENGINE", "native")
    monkeypatch.setenv("BIOMNI_WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.setenv("BIOMNI_EXECUTOR_URL", "http://executor.invalid")

    installed_calls: list[dict[str, Any]] = []
    package_list: list[dict[str, str]] = []
    captured_events: list[dict[str, Any]] = []

    class _FakeResumeExecutor:
        def __init__(self, _url: str):
            pass

        def list_project_packages(self, env_id: str) -> dict[str, Any]:
            return {
                "env_id": env_id,
                "python": {"packages": list(package_list)},
                "r": {"packages": []},
            }

        def install_project_packages(
            self, env_id: str, *, ecosystem: str, packages: list[str], source: str | None = None
        ) -> dict[str, Any]:
            installed_calls.append(
                {"env_id": env_id, "ecosystem": ecosystem, "packages": list(packages), "source": source}
            )
            for pkg in packages:
                package_list.append({"name": pkg, "version": "1.0.0"})
            return {"ok": True, "installed": list(packages), "duration_seconds": 0.05}

    fake_llm = _FakeChatModel(
        turns=[
            AIMessage(
                content="Packages installed; analysis complete.",
                usage_metadata={"input_tokens": 90, "output_tokens": 12, "total_tokens": 102},
            )
        ]
    )
    monkeypatch.setattr(runtime_main, "ExecutorClient", _FakeResumeExecutor)
    monkeypatch.setattr("omics_assistant.llm.get_llm", lambda **_kw: fake_llm)

    app = create_runtime_app()
    with TestClient(app) as client:
        resp = client.post(
            "/sessions/sess-pkg-nat/runs/run-pkg-nat/resume",
            json={
                "approval_id": "appr-pkg-nat",
                "action": "approve",
                "checkpoint": {
                    "workspace_path": str(tmp_path),
                    "approval_kind": "package_install",
                    "package_request": {
                        "ecosystem": "python",
                        "packages": ["scanpy", "anndata"],
                        "source": "pypi",
                    },
                    "message": "Run single-cell clustering",
                    "task_context": {"project_id": "proj-sc"},
                },
            },
        )
        assert resp.status_code == 200
        captured_events = _parse_sse_events(resp.text)

    assert installed_calls == [
        {"env_id": "proj-sc", "ecosystem": "python", "packages": ["scanpy", "anndata"], "source": "pypi"}
    ]

    # Verify package_install_started streams BEFORE install_project_packages returns (deterministic gate).
    release_install = threading.Event()
    install_finished = threading.Event()

    class _GatedExecutor(_FakeResumeExecutor):
        def install_project_packages(
            self, env_id: str, *, ecosystem: str, packages: list[str], source: str | None = None
        ) -> dict[str, Any]:
            assert release_install.wait(timeout=2.0)
            install_finished.set()
            return {"ok": True, "installed": list(packages)}

    gated_adapter = NativeAgentAdapter(
        session_id="s-gate",
        run_id="r-gate",
        workspace_path=str(tmp_path),
        llm_factory=lambda: _FakeChatModel(turns=[AIMessage(content="ok")]),
        executor_client=_GatedExecutor("http://executor.invalid"),
        mcp_tools_builder=lambda **_kw: ([], []),
    )
    saw_started_before_finish = False
    try:
        for ev in gated_adapter.stream_message(
            "Continue",
            task_context={
                "project_id": "proj-sc",
                "resumed_from_checkpoint": True,
                "approval_id": "appr-gate",
                "approved_package_request": {"ecosystem": "python", "packages": ["scanpy"]},
            },
        ):
            if ev.metadata.get("phase") == "package_install_started":
                saw_started_before_finish = not install_finished.is_set()
                release_install.set()
    finally:
        release_install.set()
        gated_adapter.close()
    assert saw_started_before_finish is True

    phases = [ev.get("metadata", {}).get("phase") for ev in captured_events if ev["type"] == "trace"]
    assert "plan_resumed" in phases
    assert phases.index("package_install_started") < phases.index("package_install_completed")
    completed = next(ev for ev in captured_events if ev.get("metadata", {}).get("phase") == "package_install_completed")
    assert completed["metadata"]["ok"] is True
    assert completed["metadata"]["installed"] == ["scanpy", "anndata"]

    sys_prompt = fake_llm.recorded_inputs[0][0].content
    human_msg = fake_llm.recorded_inputs[0][1].content
    assert "resumed_from_checkpoint" not in sys_prompt
    assert "approved_package_request" not in sys_prompt
    assert "appr-pkg-nat" not in sys_prompt
    assert "scanpy==1.0.0" in sys_prompt
    assert "PACKAGE_INSTALL_SUCCEEDED" in human_msg
    assert "Do NOT call `request_package_install` again" in human_msg

    prov = next(ev for ev in captured_events if ev.get("metadata", {}).get("phase") == "runtime_provenance")
    assert prov["metadata"]["provenance"]["project_env"]["python"]["packages"][0]["name"] == "scanpy"

    done = next(ev for ev in captured_events if ev["type"] == "done")
    assert done["metadata"]["ok"] is True
    assert done["metadata"]["engine"] == "native_tool_calling"


def test_runtime_resume_native_package_install_guards_edit_invalid_mismatch_and_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from services.agent_runtime.app import main as runtime_main

    monkeypatch.setenv("BIOMNI_AGENT_ENGINE", "native")
    monkeypatch.setenv("BIOMNI_WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.setenv("BIOMNI_EXECUTOR_URL", "http://executor.invalid")

    installed_calls: list[dict[str, Any]] = []
    fail_install = {"enabled": False}

    class _FakeGuardExecutor:
        def __init__(self, _url: str):
            pass

        def list_project_packages(self, env_id: str) -> dict[str, Any]:
            return {"env_id": env_id, "python": {"packages": []}, "r": {"packages": []}}

        def install_project_packages(
            self, env_id: str, *, ecosystem: str, packages: list[str], source: str | None = None
        ) -> dict[str, Any]:
            installed_calls.append({"env_id": env_id, "ecosystem": ecosystem, "packages": list(packages)})
            if fail_install["enabled"]:
                return {"ok": False, "installed": [], "error": "wheel not found"}
            return {"ok": True, "installed": list(packages)}

    def _run_case(sid: str, rid: str, body: dict[str, Any]) -> tuple[list[dict[str, Any]], _FakeChatModel]:
        llm = _FakeChatModel(turns=[AIMessage(content="Handled.")])
        monkeypatch.setattr(runtime_main, "ExecutorClient", _FakeGuardExecutor)
        monkeypatch.setattr("omics_assistant.llm.get_llm", lambda **_kw: llm)
        app = create_runtime_app()
        with TestClient(app) as client:
            resp = client.post(f"/sessions/{sid}/runs/{rid}/resume", json=body)
            assert resp.status_code == 200
            return _parse_sse_events(resp.text), llm

    # 1. edit_and_resume MUST NOT install packages
    events_edit, llm_edit = _run_case(
        "s-edit",
        "r-edit",
        {
            "approval_id": "appr-edit",
            "action": "edit_and_resume",
            "feedback": "Use matplotlib instead.",
            "checkpoint": {
                "workspace_path": str(tmp_path),
                "approval_kind": "package_install",
                "package_request": {"ecosystem": "python", "packages": ["seaborn"]},
                "message": "Plot data",
                "task_context": {"project_id": "proj-1"},
            },
        },
    )
    assert installed_calls == []
    assert not any(ev.get("metadata", {}).get("phase") == "package_install_completed" for ev in events_edit)
    assert "Do not install unapproved packages" in llm_edit.recorded_inputs[0][1].content
    assert "Use matplotlib instead." in llm_edit.recorded_inputs[0][1].content

    # 2. Invalid package spec fails closed without calling executor
    events_bad, llm_bad = _run_case(
        "s-bad",
        "r-bad",
        {
            "approval_id": "appr-bad",
            "action": "approve",
            "checkpoint": {
                "workspace_path": str(tmp_path),
                "approval_kind": "package_install",
                "package_request": {"ecosystem": "python", "packages": ["scipy; rm -rf /"]},
                "message": "Run stats",
                "task_context": {"project_id": "proj-1"},
            },
        },
    )
    assert installed_calls == []
    bad_done = next(ev for ev in events_bad if ev["type"] == "done")
    assert bad_done["metadata"]["ok"] is False
    bad_completed = next(ev for ev in events_bad if ev.get("metadata", {}).get("phase") == "package_install_completed")
    assert bad_completed["metadata"]["ok"] is False
    assert "PACKAGE_INSTALL_FAILED" in llm_bad.recorded_inputs[0][1].content

    # 3. Cross-project env_id mismatch fails closed without calling executor
    events_mismatch, llm_mismatch = _run_case(
        "s-mm",
        "r-mm",
        {
            "approval_id": "appr-mm",
            "action": "approve",
            "checkpoint": {
                "workspace_path": str(tmp_path),
                "approval_kind": "package_install",
                "package_request": {"ecosystem": "python", "packages": ["scanpy"], "env_id": "proj-other"},
                "message": "Run scRNA",
                "task_context": {"project_id": "proj-1"},
            },
        },
    )
    assert installed_calls == []
    mm_done = next(ev for ev in events_mismatch if ev["type"] == "done")
    assert mm_done["metadata"]["ok"] is False
    assert "env_id" in llm_mismatch.recorded_inputs[0][1].content

    # 4. Executor install returning ok=False emits failure event and informs model
    fail_install["enabled"] = True
    events_fail, llm_fail = _run_case(
        "s-fail",
        "r-fail",
        {
            "approval_id": "appr-fail",
            "action": "approve",
            "checkpoint": {
                "workspace_path": str(tmp_path),
                "approval_kind": "package_install",
                "package_request": {"ecosystem": "python", "packages": ["lifelines"]},
                "message": "Run KM",
                "task_context": {"project_id": "proj-1"},
            },
        },
    )
    assert len(installed_calls) == 1
    fail_completed = next(
        ev for ev in events_fail if ev.get("metadata", {}).get("phase") == "package_install_completed"
    )
    assert fail_completed["metadata"]["ok"] is False
    assert fail_completed["metadata"]["installed"] == []
    assert fail_completed["metadata"]["error"] == "wheel not found"
    assert "wheel not found" in llm_fail.recorded_inputs[0][1].content
    assert next(ev for ev in events_fail if ev["type"] == "done")["metadata"]["ok"] is False


def test_runtime_resume_pops_stale_approved_package_request_and_adopts_env_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from services.agent_runtime.app import main as runtime_main

    monkeypatch.setenv("BIOMNI_AGENT_ENGINE", "native")
    monkeypatch.setenv("BIOMNI_WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.setenv("BIOMNI_EXECUTOR_URL", "http://executor.invalid")

    installed_calls: list[dict[str, Any]] = []

    class _FakeTenantExecutor:
        def __init__(self, _url: str):
            pass

        def list_project_packages(self, env_id: str) -> dict[str, Any]:
            return {
                "env_id": env_id,
                "python": {"packages": [{"name": "scanpy", "version": "1.10.0"}] if installed_calls else []},
                "r": {"packages": []},
            }

        def install_project_packages(
            self,
            env_id: str,
            *,
            ecosystem: str,
            packages: list[str],
            source: str | None = None,
            tenant_uid: int | None = None,
        ) -> dict[str, Any]:
            installed_calls.append(
                {
                    "env_id": env_id,
                    "ecosystem": ecosystem,
                    "packages": list(packages),
                    "source": source,
                    "tenant_uid": tenant_uid,
                }
            )
            return {"ok": True, "installed": list(packages), "duration_seconds": "invalid-duration"}

    def _run(sid: str, rid: str, body: dict[str, Any]) -> tuple[list[dict[str, Any]], _FakeChatModel]:
        llm = _FakeChatModel(turns=[AIMessage(content="ok")])
        monkeypatch.setattr(runtime_main, "ExecutorClient", _FakeTenantExecutor)
        monkeypatch.setattr("omics_assistant.llm.get_llm", lambda **_kw: llm)
        app = create_runtime_app()
        with TestClient(app) as client:
            resp = client.post(f"/sessions/{sid}/runs/{rid}/resume", json=body)
            assert resp.status_code == 200
            return _parse_sse_events(resp.text), llm

    stale = {"ecosystem": "python", "packages": ["stale-pkg"], "env_id": "proj-1"}

    # Stale approved_package_request in checkpoint.task_context must be stripped on edit_and_resume,
    # plan approval, and package_install approve with missing package_request payload.
    _run(
        "s-stale-1",
        "r-stale-1",
        {
            "approval_id": "ap-1",
            "action": "edit_and_resume",
            "feedback": "No installs",
            "checkpoint": {
                "workspace_path": str(tmp_path),
                "approval_kind": "package_install",
                "package_request": {"ecosystem": "python", "packages": ["new-pkg"]},
                "task_context": {"project_id": "proj-1", "approved_package_request": stale},
            },
        },
    )
    _run(
        "s-stale-2",
        "r-stale-2",
        {
            "approval_id": "ap-2",
            "action": "approve",
            "checkpoint": {
                "workspace_path": str(tmp_path),
                "approval_kind": "plan",
                "task_context": {"project_id": "proj-1", "approved_package_request": stale},
            },
        },
    )
    _events_missing, llm_missing = _run(
        "s-stale-3",
        "r-stale-3",
        {
            "approval_id": "ap-3",
            "action": "approve",
            "checkpoint": {
                "workspace_path": str(tmp_path),
                "approval_kind": "package_install",
                "task_context": {"project_id": "proj-1", "approved_package_request": stale},
            },
        },
    )
    assert installed_calls == []
    assert "did not include a valid package request payload" in llm_missing.recorded_inputs[0][1].content

    # Cold resume without task_context project_id/env_id adopts package_request.env_id,
    # forwards tenant_uid, survives non-numeric duration_seconds, and refreshes provenance.
    events_adopt, _llm_adopt = _run(
        "s-adopt",
        "r-adopt",
        {
            "approval_id": "ap-adopt",
            "action": "approve",
            "checkpoint": {
                "workspace_path": str(tmp_path),
                "approval_kind": "package_install",
                "package_request": {"ecosystem": "python", "packages": ["scanpy"], "env_id": "proj-cold"},
                "task_context": {"tenant_uid": 1007},
            },
        },
    )
    assert installed_calls == [
        {
            "env_id": "proj-cold",
            "ecosystem": "python",
            "packages": ["scanpy"],
            "source": None,
            "tenant_uid": 1007,
        }
    ]
    prov = next(ev for ev in events_adopt if ev.get("metadata", {}).get("phase") == "runtime_provenance")
    assert prov["metadata"]["provenance"]["project_env"]["python"]["packages"][0]["name"] == "scanpy"
    completed = next(ev for ev in events_adopt if ev.get("metadata", {}).get("phase") == "package_install_completed")
    assert completed["metadata"]["ok"] is True
    assert isinstance(completed["metadata"]["duration_seconds"], float)


def test_run_install_packages_strict_ok_stderr_and_http_error_detail(tmp_path: Path):
    import io
    from urllib.error import HTTPError

    from services.agent_runtime.app.native_agent.tools import _run_install_packages

    class _ScriptedInstallExecutor:
        def __init__(self, responses: list[Any]):
            self._responses = list(responses)

        def install_project_packages(
            self, env_id: str, *, ecosystem: str, packages: list[str], source: str | None = None
        ):
            resp = self._responses.pop(0)
            if isinstance(resp, BaseException):
                raise resp
            return resp

    exec_client = _ScriptedInstallExecutor(
        [
            {},
            {"ok": False, "installed": [], "stderr": "ERROR: No matching distribution found for ghostpkg"},
            HTTPError(
                "http://executor.invalid/envs/proj-1/packages",
                507,
                "Insufficient Storage",
                {},
                io.BytesIO(b'{"detail":"overlay quota exceeded"}'),
            ),
            "unexpected-string-response",
        ]
    )
    ctx, events = _make_tool_ctx(tmp_path, executor_client=exec_client)
    ctx.env_id = "proj-1"

    # 1. Missing ok key must fail closed
    r1 = _run_install_packages(ctx, approval_id="a1", package_request={"ecosystem": "python", "packages": ["scipy"]})
    assert r1.startswith("PACKAGE_INSTALL_FAILED")
    assert events[-1]["metadata"]["ok"] is False
    assert events[-1]["metadata"]["installed"] == []

    # 2. ok=False with empty installed keeps installed=[] and surfaces stderr
    r2 = _run_install_packages(ctx, approval_id="a2", package_request={"ecosystem": "python", "packages": ["ghostpkg"]})
    assert r2.startswith("PACKAGE_INSTALL_FAILED")
    assert events[-1]["metadata"]["ok"] is False
    assert events[-1]["metadata"]["installed"] == []
    assert "No matching distribution found for ghostpkg" in str(events[-1]["metadata"]["error"])

    # 3. HTTPError extracts JSON detail
    r3 = _run_install_packages(ctx, approval_id="a3", package_request={"ecosystem": "python", "packages": ["torch"]})
    assert "HTTP 507: overlay quota exceeded" in r3
    assert events[-1]["metadata"]["error"] == "HTTP 507: overlay quota exceeded"

    # 4. Non-dict response fails closed cleanly
    r4 = _run_install_packages(ctx, approval_id="a4", package_request={"ecosystem": "python", "packages": ["numpy"]})
    assert r4.startswith("PACKAGE_INSTALL_FAILED")
    assert events[-1]["metadata"]["ok"] is False
    assert events[-1]["metadata"]["installed"] == []
