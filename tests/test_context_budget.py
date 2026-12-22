from __future__ import annotations

import importlib.util
import sys
import types
from typing import TYPE_CHECKING
from unittest.mock import MagicMock

from biomni.agent.a1 import A1
from biomni.agent.context_budget import (
    DEFAULT_MAX_GENERATE_CALLS,
    ExecutionStuckTracker,
    compute_recursion_limit,
    extract_error_signature,
    format_execution_output_for_context,
    has_execution_error_marker,
    is_premature_plan_solution,
    prepare_messages_for_llm,
    prune_historical_observations,
    resolve_max_generate_calls,
    sanitize_execution_log,
)
from biomni.agent.response_parser import recover_a1_action_from_reasoning
from biomni.agent.runtime_adapter import BiomniRuntimeAdapter
from langchain_core.messages import AIMessage, HumanMessage
from services.fusion_api.app.artifact_helpers import _workspace_file_snapshot
from services.fusion_api.app.main_models import ChatSession

if TYPE_CHECKING:
    from pathlib import Path


def test_default_budget_and_dynamic_recursion_limit(monkeypatch):
    monkeypatch.delenv("BIOMNI_MAX_GENERATE_CALLS", raising=False)
    assert resolve_max_generate_calls() == DEFAULT_MAX_GENERATE_CALLS == 50
    assert compute_recursion_limit(50) == 110
    assert compute_recursion_limit(10) == 50
    assert compute_recursion_limit(80) == 170

    monkeypatch.setenv("BIOMNI_MAX_GENERATE_CALLS", "32")
    assert resolve_max_generate_calls() == 32


def test_sanitize_execution_log_strips_ansi_progress_bars_and_warning_spam():
    raw = "\n".join(
        [
            "\x1b[32mStarting DESeq2...\x1b[0m",
            "0% |    |\r50% |##  |\r100% |####| done",
            *[f"/opt/pkg/calc.py:42: RuntimeWarning: divide by zero for sample S{i:03d}" for i in range(1, 50)],
            "Final summary: 120 DEGs",
        ]
    )
    cleaned = sanitize_execution_log(raw)
    assert "\x1b[" not in cleaned
    assert "Starting DESeq2..." in cleaned
    assert "0% |    |" not in cleaned
    assert "50% |##  |" not in cleaned
    assert "100% |####| done" in cleaned
    assert "similar warning lines" in cleaned
    assert "Final summary: 120 DEGs" in cleaned
    assert len(cleaned) < len(raw) / 4


def test_format_execution_output_prioritizes_stderr_tail_and_offloads_to_scratch(tmp_path):
    noisy_stdout = "\n".join(f"row_{i}: gene_{i} count={i * 10}" for i in range(600))
    long_stderr = (
        "Warning preamble\n"
        + "\n".join(f"  File 'helper.py', line {i}, in step_{i}" for i in range(250))
        + "\nTraceback (most recent call last):\n"
        "  File 'analysis.py', line 99, in <module>\n"
        "    res = df['missing_col']\n"
        "KeyError: 'missing_col'\n"
    )
    formatted = format_execution_output_for_context(
        stdout=noisy_stdout,
        stderr=long_stderr,
        exit_code=1,
        workspace_path=str(tmp_path),
        step_index=3,
        run_id="run-abc123",
    )

    assert "KeyError: 'missing_col'" in formatted
    assert "[stderr (exit_code=1)]" in formatted
    assert "[stdout (tail)]" in formatted
    assert ".scratch/logs/run-abc123-step-03.log" in formatted

    log_file = tmp_path / ".scratch" / "logs" / "run-abc123-step-03.log"
    assert log_file.is_file()
    log_text = log_file.read_text(encoding="utf-8")
    assert "row_0: gene_0" in log_text
    assert "KeyError: 'missing_col'" in log_text

    # Confirm .scratch/logs is excluded from both runtime adapter and fusion_api artifact snapshots
    adapter = BiomniRuntimeAdapter(a1_factory=lambda: MagicMock(), session_id="s1", workspace_path=str(tmp_path))
    assert list(adapter._iter_workspace_artifact_files(tmp_path)) == []
    session = ChatSession(id="s1", title="t", workspace_path=str(tmp_path))
    assert _workspace_file_snapshot(tmp_path.parent, session) == {}


def test_prune_historical_observations_keeps_recent_and_compacts_older():
    messages = [HumanMessage(content="Analyze TCGA")]
    for step in range(1, 6):
        body = (
            f"STEP_{step}_HEAD "
            + ("x" * 2200)
            + f" STEP_{step}_TAIL\n[Full error log saved to .scratch/logs/step-{step:02d}.log; inspect specific lines only if needed.]"
        )
        messages.append(AIMessage(content=f"<execute>print({step})</execute>"))
        messages.append(AIMessage(content=f"<observation>{body}</observation>"))

    pruned = prune_historical_observations(messages, keep_recent=3, max_chars=1200)

    # Original messages must remain untouched
    assert len(messages[2].content) > 2000
    assert "earlier observation compacted" not in messages[2].content

    # First two observations (steps 1 and 2) are compacted while preserving head, tail, and log pointer
    for obs_idx, step in ((2, 1), (4, 2)):
        text = pruned[obs_idx].content
        assert "earlier observation compacted" in text
        assert f"STEP_{step}_HEAD" in text
        assert f"STEP_{step}_TAIL" in text
        assert f".scratch/logs/step-{step:02d}.log" in text
        assert len(text) < 1400

    # Last 3 observations (steps 3, 4, 5) stay full-length
    for obs_idx in (6, 8, 10):
        assert pruned[obs_idx].content == messages[obs_idx].content


def test_execution_stuck_tracker_escalates_and_resets_on_success():
    tracker = ExecutionStuckTracker()

    d1 = tracker.record(code="x = d['a']", stderr="KeyError: 'a'", exit_code=1)
    assert d1.action == "self_heal"
    assert not tracker.force_wrap_up

    d2 = tracker.record(code="# retry\nx = d['a']", stderr="KeyError: 'a'", exit_code=1)
    assert d2.action == "change_strategy"
    assert not tracker.force_wrap_up

    # Identical failing code 3rd time triggers graceful wrap-up
    d3 = tracker.record(code="x = d['a']", stderr="KeyError: 'a'", exit_code=1)
    assert d3.action == "wrap_up"
    assert tracker.force_wrap_up is True

    # New tracker: distinct errors escalate at 3 (change_strategy) and 5 (wrap_up), resetting on success
    t2 = ExecutionStuckTracker()
    assert t2.record(code="a()", stderr="ValueError: 1", exit_code=1).action == "self_heal"
    assert t2.record(code="b()", stderr="TypeError: 2", exit_code=1).action == "self_heal"
    assert t2.record(code="c()", stderr="IndexError: 3", exit_code=1).action == "change_strategy"
    # Success resets failure streak
    assert t2.record(code="ok()", stdout="done", exit_code=0).action == "none"
    assert t2.consecutive_failures == 0
    assert t2.record(code="d()", stderr="ValueError: 4", exit_code=1).action == "self_heal"


def _make_lightweight_a1(tmp_path: Path) -> A1:
    agent = A1.__new__(A1)
    agent.module2api = {}
    agent.data_lake_dict = {}
    agent.library_content_dict = {}
    agent.path = str(tmp_path)
    agent.timeout_seconds = 60
    agent._custom_tools = {}
    agent._custom_data = {}
    agent._custom_software = {}
    agent.know_how_loader = MagicMock(documents={})
    agent.use_tool_retriever = False
    agent.llm = MagicMock()
    return agent


def test_a1_injects_final_turn_wrap_up_and_tracks_last_input_tokens(tmp_path):
    agent = _make_lightweight_a1(tmp_path)
    agent.max_generate_calls = 3
    seen_system_prompts: list[str] = []

    def fake_invoke(messages):
        seen_system_prompts.append(str(messages[0].content))
        call_num = len(seen_system_prompts)
        usage = {"input_tokens": call_num * 1000, "output_tokens": 200, "total_tokens": call_num * 1000 + 200}
        if call_num < 3:
            return AIMessage(content=f"<execute>print({call_num})</execute>", usage_metadata=usage)
        return AIMessage(content="<solution>Verified final summary.</solution>", usage_metadata=usage)

    agent.llm.invoke.side_effect = fake_invoke
    agent.configure()
    agent._execute_graph_step = lambda state: {
        **state,
        "messages": [*state["messages"], AIMessage(content="<observation>ok</observation>")],
    }

    steps = list(agent.go_stream("analyze data"))
    assert any("Verified final summary." in step.get("output", "") for step in steps)
    assert len(seen_system_prompts) == 3
    assert "[FINAL TURN — CONCLUDE NOW]" in seen_system_prompts[2]
    # Cumulative input_tokens is 1000+2000+3000=6000, while last_input_tokens is 3000
    assert agent._last_run_usage["input_tokens"] == 6000
    assert agent._last_run_usage["last_input_tokens"] == 3000
    assert agent._effective_recursion_limit() == 50


def test_a1_stuck_tracker_triggers_strategy_pivot_and_graceful_wrap_up(tmp_path, monkeypatch):
    agent = _make_lightweight_a1(tmp_path)
    agent.max_generate_calls = 20
    seen_system_prompts: list[str] = []

    def fake_invoke(messages):
        seen_system_prompts.append(str(messages[0].content))
        if "[FINAL TURN — CONCLUDE GRACEFULLY]" in str(messages[0].content):
            return AIMessage(content="<solution>Concluded cleanly with objective limitation noted.</solution>")
        return AIMessage(content="<execute>raise KeyError('gene')</execute>")

    agent.llm.invoke.side_effect = fake_invoke
    monkeypatch.setattr(
        "biomni.agent.a1.run_python_repl", lambda _code: "Traceback (most recent call last):\nKeyError: 'gene'"
    )
    agent.configure()

    steps = list(agent.go_stream("fetch gene"))
    assert len(seen_system_prompts) == 4
    assert "[FINAL TURN — CONCLUDE GRACEFULLY]" in seen_system_prompts[-1]
    assert any("Concluded cleanly with objective limitation noted." in step.get("output", "") for step in steps)


def test_prepare_messages_for_llm_converts_observations_without_mutating_state():
    messages = [HumanMessage(content="Analyze TCGA")]
    for step in range(1, 5):
        body = f"STEP_{step} " + ("y" * 2000)
        messages.append(AIMessage(content=f"<execute>print({step})</execute>"))
        messages.append(AIMessage(content=f"<observation>{body}</observation>"))

    prepared = prepare_messages_for_llm(messages, keep_recent=3, max_chars=1200)

    # Original state messages stay AIMessage and full-length
    assert isinstance(messages[2], AIMessage)
    assert len(messages[2].content) > 2000

    # In prepared messages: execute turns stay AIMessage, observation turns become HumanMessage
    assert isinstance(prepared[1], AIMessage)
    assert isinstance(prepared[2], HumanMessage)
    assert "earlier observation compacted" in prepared[2].content
    assert isinstance(prepared[8], HumanMessage)
    assert len(prepared[8].content) > 2000


def test_tool_failure_dict_triggers_error_detection_and_stuck_tracker():
    payload = "{'success': False, 'error': \"Error querying LLM: No module named 'langchain_core'\"}"
    assert has_execution_error_marker(payload, "", 0) is True
    sig = extract_error_signature(payload, "", 0)
    assert sig is not None and sig.startswith("tool_error:")

    tracker = ExecutionStuckTracker()
    assert tracker.record(code="query_cbioportal(prompt='x')", stdout=payload, exit_code=0).action == "self_heal"
    assert tracker.record(code="query_cbioportal(prompt='y')", stdout=payload, exit_code=0).action == "change_strategy"


def test_a1_sends_human_message_observations_and_gpt_sandbox_guidance(tmp_path):
    agent = _make_lightweight_a1(tmp_path)
    agent.llm.model_name = "gpt-6-luna"
    seen_calls: list[list] = []

    def fake_invoke(messages):
        seen_calls.append(messages)
        if len(seen_calls) == 1:
            return AIMessage(content="<execute>print('hi')</execute>")
        return AIMessage(content="<solution>Done.</solution>")

    agent.llm.invoke.side_effect = fake_invoke
    agent.configure()
    agent._execute_graph_step = lambda state: {
        **state,
        "messages": [*state["messages"], AIMessage(content="<observation>hi</observation>")],
    }

    steps = list(agent.go_stream("test"))
    assert any("Done." in s.get("output", "") for s in steps)
    assert len(seen_calls) == 2

    first_system = str(seen_calls[0][0].content)
    assert "live isolated Python/Bash/R sandbox" in first_system
    assert "query_*" in first_system

    # Turn 2 sees the observation as HumanMessage even though state holds AIMessage
    second_call_obs = seen_calls[1][-1]
    assert isinstance(second_call_obs, HumanMessage)
    assert second_call_obs.content.startswith("<observation>hi</observation>")
    assert "Continue executing" in second_call_obs.content


def test_prepare_messages_for_llm_continuation_hint_only_on_last_observation():
    messages = [
        HumanMessage(content="Run workflow"),
        AIMessage(content="<execute>step1()</execute>"),
        AIMessage(content="<observation>obs1</observation>"),
        AIMessage(content="<execute>step2()</execute>"),
        AIMessage(content="<observation>obs2</observation>"),
    ]
    prepared = prepare_messages_for_llm(messages, include_continuation_hint=True)
    assert prepared[2].content == "<observation>obs1</observation>"
    assert "Continue executing" not in prepared[2].content
    assert prepared[4].content.startswith("<observation>obs2</observation>")
    assert "Continue executing" in prepared[4].content


def test_a1_recovers_execute_from_reasoning_content_when_content_empty(tmp_path, monkeypatch):
    agent = _make_lightweight_a1(tmp_path)
    calls = 0

    def fake_invoke(_messages):
        nonlocal calls
        calls += 1
        if calls == 1:
            return AIMessage(content="", additional_kwargs={"reasoning_content": "<execute>print('ok')</execute>"})
        return AIMessage(content="<solution>All done.</solution>")

    agent.llm.invoke.side_effect = fake_invoke
    monkeypatch.setattr("biomni.agent.a1.run_python_repl", lambda _code: "ok")
    agent.configure()

    steps = list(agent.go_stream("run ok"))
    assert calls == 2
    assert any("All done." in step.get("output", "") for step in steps)


def test_recover_a1_action_from_reasoning_strips_cot_noise_and_keeps_tool_call():
    noisy = (
        "1. [ ] Query API\n1. [ ] Query API\n1. [ ] Query API\n"
        '<tool_call>{"name":"TodoWrite","arguments":{"mode":"create","steps":[{"title":"Step 1","status":"in_progress"}]}}</tool_call>\n'
        "<execute>print('clean')</execute> trailing chatter"
    )
    recovered = recover_a1_action_from_reasoning(noisy)
    assert recovered is not None
    assert "1. [ ] Query API" not in recovered
    assert "trailing chatter" not in recovered
    assert recovered.startswith('<tool_call>{"name":"TodoWrite"')
    assert recovered.endswith("<execute>print('clean')</execute>")


def test_is_premature_plan_solution_detects_plans_and_respects_no_exec_cues():
    assert is_premature_plan_solution(
        "<solution>我会先核实 cBioPortal 研究元数据。</solution>", user_task="请分析 TCGA 数据"
    )
    assert is_premature_plan_solution("<solution>1. [ ] Query API\n2. [ ] Plot KM</solution>", user_task="Analyze")
    assert not is_premature_plan_solution(
        "<solution>我会先总结分析原则。</solution>",
        user_task="仅讨论分析方法，不运行代码。",
    )
    assert not is_premature_plan_solution(
        "<solution>TP53 是抑癌基因，通常无需执行代码即可回答。</solution>",
        user_task="解释 TP53 功能",
    )


def test_a1_nudges_once_on_premature_plan_solution_and_prefers_reasoning_execute(tmp_path, monkeypatch):
    agent = _make_lightweight_a1(tmp_path)
    calls = 0

    def fake_invoke(_messages):
        nonlocal calls
        calls += 1
        if calls == 1:
            return AIMessage(content="<solution>我会先核实 cBioPortal 队列并计算突变频率。</solution>")
        if calls == 2:
            return AIMessage(content="<execute>print('computed')</execute>")
        return AIMessage(content="<solution>Verified results: 505 samples.</solution>")

    agent.llm.invoke.side_effect = fake_invoke
    monkeypatch.setattr("biomni.agent.a1.run_python_repl", lambda _code: "computed")
    agent.configure()

    steps = list(agent.go_stream("请直接调用 cBioPortal 公开 API 分析 TCGA 数据"))
    assert calls == 3
    assert any("Verified results: 505 samples." in step.get("output", "") for step in steps)

    # Also verify <execute> inside reasoning_content wins over premature <solution> in content
    agent2 = _make_lightweight_a1(tmp_path)
    calls2 = 0

    def fake_invoke2(_messages):
        nonlocal calls2
        calls2 += 1
        if calls2 == 1:
            return AIMessage(
                content="<solution>我会先核实接口。</solution>",
                additional_kwargs={"reasoning_content": "<execute>print('from_reasoning')</execute>"},
            )
        return AIMessage(content="<solution>Done from reasoning execute.</solution>")

    agent2.llm.invoke.side_effect = fake_invoke2
    monkeypatch.setattr("biomni.agent.a1.run_python_repl", lambda _code: "from_reasoning")
    agent2.configure()

    steps2 = list(agent2.go_stream("Run API query"))
    assert calls2 == 2
    assert any("Done from reasoning execute." in step.get("output", "") for step in steps2)


def test_database_query_llm_for_api_returns_actionable_guidance_without_langchain(monkeypatch):
    if importlib.util.find_spec("Bio") is None:
        bio_mod = types.ModuleType("Bio")
        blast_mod = types.ModuleType("Bio.Blast")
        blast_mod.NCBIWWW = object()
        blast_mod.NCBIXML = object()
        seq_mod = types.ModuleType("Bio.Seq")
        seq_mod.Seq = object()
        monkeypatch.setitem(sys.modules, "Bio", bio_mod)
        monkeypatch.setitem(sys.modules, "Bio.Blast", blast_mod)
        monkeypatch.setitem(sys.modules, "Bio.Seq", seq_mod)

    from biomni.tool.database import _query_llm_for_api

    monkeypatch.setitem(sys.modules, "langchain_core.messages", None)
    res = _query_llm_for_api(prompt="find luad", schema=None, system_template="sys")
    assert res["success"] is False
    assert "endpoint=" in res["error"]
    assert "requests.get" in res["error"]
