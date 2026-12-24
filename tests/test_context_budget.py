from __future__ import annotations

import importlib.util
import sys
import types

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
from langchain_core.messages import AIMessage, HumanMessage
from services.biomni_runtime.app.native_agent import NativeAgentAdapter
from services.fusion_api.app.artifact_helpers import _workspace_file_snapshot
from services.fusion_api.app.main_models import ChatSession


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
    adapter = NativeAgentAdapter(session_id="s1", workspace_path=str(tmp_path))
    assert list(adapter._iter_workspace_artifact_files(tmp_path)) == []
    adapter.close()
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
