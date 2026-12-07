"""Offline tests for P1-6 real HITL checkpoint suspension & in-place resume."""

from __future__ import annotations

import socket
import threading
import time
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any

import uvicorn
from biomni.agent.a1 import A1
from biomni.agent.plan_approval import PlanApprovalGate, is_readonly_inspection_code
from biomni.agent.runtime_adapter import BiomniRuntimeAdapter
from biomni.agent.runtime_client import BiomniRuntimeClient
from fastapi.testclient import TestClient
from services.biomni_runtime.app.main import create_app as create_runtime_app
from services.fusion_api.app.main import create_app as create_fusion_app


class _ScriptedLLM:
    """Deterministic fake LLM for real A1 LangGraph workflow tests."""

    def __init__(self, responses: list[str]) -> None:
        self._responses = list(responses)
        self.calls: list[list[Any]] = []

    def invoke(self, messages: list[Any]) -> SimpleNamespace:
        self.calls.append(list(messages))
        if not self._responses:
            raise AssertionError("Unexpected extra LLM invocation")
        return SimpleNamespace(
            content=self._responses.pop(0), usage_metadata={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}
        )


def _make_lightweight_a1(
    responses: list[str],
    *,
    execute_log: list[str] | None = None,
    timeout_seconds: float | None = None,
) -> tuple[A1, _ScriptedLLM]:
    """Build a real LangGraph-compiled A1 instance with scripted LLM and safe local executor."""
    agent = A1.__new__(A1)
    llm = _ScriptedLLM(responses)
    agent.llm = llm
    agent.path = "/tmp"
    agent.module2api = {}
    agent.data_lake_dict = {}
    agent.library_content_dict = {}
    agent.know_how_loader = SimpleNamespace(documents=[])
    agent.use_tool_retriever = False
    agent.max_generate_calls = 10
    agent.self_critic = False
    agent.require_execution = False
    agent.delegate_execution = False
    agent.configure(self_critic=False)
    if timeout_seconds is not None:
        agent._plan_approval_timeout_seconds = timeout_seconds

    def _fake_execute_graph_step(state: dict[str, Any]) -> dict[str, Any]:
        from biomni.agent.execution_blocks import extract_a1_execution_block
        from langchain_core.messages import AIMessage

        last_msg = str(state["messages"][-1].content)
        block = extract_a1_execution_block(last_msg)
        code = block.code if block is not None else ""
        if execute_log is not None:
            execute_log.append(code)
        state["messages"].append(
            AIMessage(
                content=f"<observation>executed: {code.strip().splitlines()[0] if code.strip() else 'empty'}</observation>"
            )
        )
        return state

    agent._execute_graph_step = _fake_execute_graph_step  # type: ignore[method-assign]
    return agent, llm


@contextmanager
def _running_runtime_and_fusion(
    a1_factory: Any,
    *,
    tmp_path: Any,
):
    """Run real biomni_runtime over ephemeral localhost HTTP + Fusion API TestClient.

    Starlette's in-memory TestClient buffers StreamingResponse bodies until completion,
    so serving biomni_runtime over a real ephemeral localhost TCP socket exercises
    genuine incremental SSE delivery, real suspension, and real in-place resume.
    """
    runtime_app = create_runtime_app(
        adapter_factory=lambda *, session_id, run_id=None, workspace_path=None: BiomniRuntimeAdapter(
            a1_factory=a1_factory,
            session_id=session_id,
            run_id=run_id,
            workspace_path=workspace_path,
        )
    )
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    config = uvicorn.Config(runtime_app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None  # type: ignore[method-assign]
    thread = threading.Thread(target=server.run, name=f"test-runtime-{port}", daemon=True)
    thread.start()
    assert _wait_until(lambda: server.started, timeout=5.0)
    try:
        base_url = f"http://127.0.0.1:{port}"
        fusion_app = create_fusion_app(
            runtime_client_factory=lambda: BiomniRuntimeClient(base_url, stream_timeout_seconds=15),
            workspace_root=str(tmp_path),
            runtime_heartbeat_seconds=0.05,
            runtime_max_seconds=30.0,
        )
        yield TestClient(fusion_app), base_url
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)


def _wait_until(predicate: Any, *, timeout: float = 5.0, interval: float = 0.02) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


def test_readonly_inspection_code_classifier_allows_inspection_and_gates_heavy_work():
    assert is_readonly_inspection_code(
        "import pandas as pd\ndf = pd.read_csv('counts.csv')\nprint(df.shape, df.isna().sum())"
    )
    assert is_readonly_inspection_code("pd.crosstab(meta['group'], meta['batch'])")
    assert is_readonly_inspection_code("ls -la uploads && head -n 5 uploads/counts.csv")
    assert not is_readonly_inspection_code(
        "from pydeseq2.dds import DeseqDataSet\ndds = DeseqDataSet(counts=df, metadata=meta)"
    )
    assert not is_readonly_inspection_code("library(DESeq2)\ndds <- DESeqDataSetFromMatrix(counts, meta, ~ condition)")
    assert not is_readonly_inspection_code("import matplotlib.pyplot as plt\nplt.savefig('volcano.png')")
    assert not is_readonly_inspection_code("df.to_csv('results/deg.csv')")


def test_plan_approval_gate_supports_pre_wait_resolution_and_cancel():
    gate = PlanApprovalGate()
    gate.open("apr-1")
    assert gate.resolve("apr-1", "edit_and_resume", feedback="Use Control as reference") is True
    assert gate.resolve("apr-1", "approve") is False  # already decided
    decision = gate.wait("apr-1", timeout_seconds=1.0)
    assert decision.action == "edit_and_resume"
    assert decision.feedback == "Use Control as reference"

    gate2 = PlanApprovalGate()
    gate2.open("apr-2")
    gate2.cancel()
    cancelled = gate2.wait("apr-2", timeout_seconds=1.0)
    assert cancelled.action == "cancel"


def test_plan_mode_runs_readonly_inspection_suspends_and_resumes_in_place_on_approve(tmp_path):
    execute_log: list[str] = []
    llm_holder: dict[str, _ScriptedLLM] = {}

    def _factory() -> A1:
        agent, llm = _make_lightweight_a1(
            [
                # Step 1: read-only inspection (MUST auto-run without interrupting)
                "<think>Inspect counts first.</think><execute>import pandas as pd\nprint('shape=(100,6)')</execute>",
                # Step 2: propose plan via EnterPlanMode (MUST suspend in awaiting_approval)
                (
                    "<think>Inspection done; ask approval.</think>"
                    '<tool_call>{"name":"EnterPlanMode","arguments":{"approval_id":"apr-deseq",'
                    '"summary":"Run DESeq2 comparing Treated vs Control.",'
                    '"steps":[{"title":"Inspect counts","status":"completed"},'
                    '{"title":"Run DESeq2","status":"pending"}]}}</tool_call>'
                ),
                # Step 3: only reached AFTER approve!
                "<think>Approved; running DESeq2.</think><execute>from pydeseq2.dds import DeseqDataSet\nprint('DE done')</execute>",
                # Step 4: final answer in the SAME run
                "<think>Report verified results.</think><solution>DESeq2 completed in-place after approval.</solution>",
            ],
            execute_log=execute_log,
        )
        llm_holder["llm"] = llm
        return agent

    with _running_runtime_and_fusion(_factory, tmp_path=tmp_path) as (fusion, _runtime_url):
        assert fusion.post("/api/v1/sessions", json={"session_id": "sess-approve"}).status_code == 200

        sse_holder: dict[str, str] = {}

        def _run_message_stream() -> None:
            resp = fusion.post(
                "/api/v1/sessions/sess-approve/messages",
                json={"message": "Analyze RNA-seq data", "execution_mode": "plan"},
            )
            assert resp.status_code == 200
            sse_holder["body"] = resp.text

        stream_thread = threading.Thread(target=_run_message_stream, daemon=True)
        stream_thread.start()

        # Wait until the run genuinely suspends in awaiting_approval
        assert _wait_until(
            lambda: (
                fusion.get("/api/v1/sessions/sess-approve/plan-approval").json()["approval"].get("status") == "pending"
            )
        )
        # Read-only inspection ran automatically; heavy step has NOT run yet!
        assert len(execute_log) == 1
        assert "shape=(100,6)" in execute_log[0]
        assert len(llm_holder["llm"].calls) == 2

        # Verify awaiting_approval across sessions, projection, and runs
        sessions_list = fusion.get("/api/v1/sessions").json()["sessions"]
        assert sessions_list[0]["latest_run_status"] == "awaiting_approval"
        projection = fusion.get("/api/v1/sessions/sess-approve/projection").json()
        assert projection["active_run"]["status"] == "awaiting_approval"
        run_id = projection["active_run"]["id"]

        # Approve and resume in-place!
        approve_resp = fusion.post(
            f"/api/v1/sessions/sess-approve/runs/{run_id}/plan-approval",
            json={"approval_id": "apr-deseq", "action": "approve"},
        )
        assert approve_resp.status_code == 200
        approve_body = approve_resp.json()
        assert approve_body["resumed"] is True
        assert approve_body["action"] == "approve"
        assert approve_body["approval"]["status"] == "approved"

        stream_thread.join(timeout=5.0)
        assert not stream_thread.is_alive()

        # Same single run completed with BOTH steps executed!
        runs = fusion.get("/api/v1/sessions/sess-approve/runs").json()["runs"]
        assert len(runs) == 1
        assert runs[0]["id"] == run_id
        assert runs[0]["status"] == "completed"
        assert len(execute_log) == 2
        assert "DeseqDataSet" in execute_log[1]
        assert fusion.get("/api/v1/sessions").json()["sessions"][0]["latest_run_status"] == "completed"

        # SSE stream contains enter_plan_mode -> plan_approved -> final_answer -> done
        assert "event: enter_plan_mode" in sse_holder["body"]
        assert "event: plan_approved" in sse_holder["body"]
        assert "DESeq2 completed in-place after approval." in sse_holder["body"]
        assert "event: done" in sse_holder["body"]


def test_plan_mode_edit_and_resume_injects_user_feedback_into_resumed_a1_state(tmp_path):
    execute_log: list[str] = []
    llm_holder: dict[str, _ScriptedLLM] = {}

    def _factory() -> A1:
        agent, llm = _make_lightweight_a1(
            [
                # Model tries heavy PyDESeq2 directly in plan mode -> auto-intercepted before execution!
                "<think>Run PyDESeq2.</think><execute>from pydeseq2.dds import DeseqDataSet\nprint('pydeseq2')</execute>",
                # After edit_and_resume, model sees user's R DESeq2 feedback in messages!
                "<think>Switching to R DESeq2 with Control reference.</think><execute>#!R\nlibrary(DESeq2)\nprint('R DESeq2 Control ref')</execute>",
                "<think>Done.</think><solution>Completed with R DESeq2 and Control as reference group.</solution>",
            ],
            execute_log=execute_log,
        )
        llm_holder["llm"] = llm
        return agent

    with _running_runtime_and_fusion(_factory, tmp_path=tmp_path) as (fusion, _runtime_url):
        assert fusion.post("/api/v1/sessions", json={"session_id": "sess-edit"}).status_code == 200

        sse_holder: dict[str, str] = {}

        def _run_message_stream() -> None:
            resp = fusion.post(
                "/api/v1/sessions/sess-edit/messages",
                json={"message": "Run differential expression", "execution_mode": "plan"},
            )
            assert resp.status_code == 200
            sse_holder["body"] = resp.text

        stream_thread = threading.Thread(target=_run_message_stream, daemon=True)
        stream_thread.start()

        assert _wait_until(
            lambda: fusion.get("/api/v1/sessions/sess-edit/plan-approval").json()["approval"].get("status") == "pending"
        )
        # Heavy PyDESeq2 block was intercepted BEFORE execution!
        assert execute_log == []
        approval = fusion.get("/api/v1/sessions/sess-edit/plan-approval").json()["approval"]
        run_id = approval["run_id"]
        approval_id = approval["approval_id"]

        feedback_text = "改用 R DESeq2 并指定 Control 为参考组"
        edit_resp = fusion.post(
            f"/api/v1/sessions/sess-edit/runs/{run_id}/plan-approval",
            json={"approval_id": approval_id, "action": "edit_and_resume", "feedback": feedback_text},
        )
        assert edit_resp.status_code == 200
        assert edit_resp.json()["resumed"] is True
        assert edit_resp.json()["action"] == "edit_and_resume"
        assert edit_resp.json()["approval"]["feedback"] == feedback_text

        stream_thread.join(timeout=5.0)
        assert not stream_thread.is_alive()

        # Verify user modification feedback was injected directly into A1's second LLM call!
        assert len(llm_holder["llm"].calls) >= 2
        second_call_texts = [str(getattr(m, "content", "")) for m in llm_holder["llm"].calls[1]]
        assert any(feedback_text in text for text in second_call_texts)
        # Verify unapproved PyDESeq2 never executed, only revised R DESeq2 executed!
        assert len(execute_log) == 1
        assert "R DESeq2 Control ref" in execute_log[0]
        assert "Completed with R DESeq2 and Control as reference group." in sse_holder["body"]
        assert fusion.get(f"/api/v1/sessions/sess-edit/runs/{run_id}").json()["run"]["status"] == "completed"


def test_plan_mode_reject_cleanly_terminates_suspended_run_without_executing(tmp_path):
    execute_log: list[str] = []

    def _factory() -> A1:
        agent, _llm = _make_lightweight_a1(
            [
                (
                    "<think>Ask approval.</think>"
                    '<tool_call>{"name":"EnterPlanMode","arguments":{"approval_id":"apr-reject",'
                    '"summary":"Propose heavy clustering.","steps":[{"title":"Cluster","status":"pending"}]}}</tool_call>'
                ),
                "<solution>Should never be reached.</solution>",
            ],
            execute_log=execute_log,
        )
        return agent

    with _running_runtime_and_fusion(_factory, tmp_path=tmp_path) as (fusion, _runtime_url):
        assert fusion.post("/api/v1/sessions", json={"session_id": "sess-reject"}).status_code == 200

        sse_holder: dict[str, str] = {}

        def _run_message_stream() -> None:
            resp = fusion.post(
                "/api/v1/sessions/sess-reject/messages",
                json={"message": "Cluster cells", "execution_mode": "plan"},
            )
            assert resp.status_code == 200
            sse_holder["body"] = resp.text

        stream_thread = threading.Thread(target=_run_message_stream, daemon=True)
        stream_thread.start()

        assert _wait_until(
            lambda: (
                fusion.get("/api/v1/sessions/sess-reject/plan-approval").json()["approval"].get("status") == "pending"
            )
        )
        run_id = fusion.get("/api/v1/sessions/sess-reject/plan-approval").json()["approval"]["run_id"]

        reject_resp = fusion.post(
            f"/api/v1/sessions/sess-reject/runs/{run_id}/plan-approval",
            json={"approval_id": "apr-reject", "action": "reject", "feedback": "wrong sample group"},
        )
        assert reject_resp.status_code == 200
        assert reject_resp.json()["approval"]["status"] == "rejected"
        assert reject_resp.json()["approval"]["feedback"] == "wrong sample group"

        stream_thread.join(timeout=5.0)
        assert not stream_thread.is_alive()
        assert execute_log == []
        run = fusion.get(f"/api/v1/sessions/sess-reject/runs/{run_id}").json()["run"]
        assert run["status"] == "cancelled"
        assert fusion.get("/api/v1/sessions").json()["sessions"][0]["latest_run_status"] == "cancelled"
        assert "event: plan_rejected" in sse_holder["body"]
        assert "runtime_exception" not in sse_holder["body"]


def test_explicit_cancel_while_suspended_wakes_gate_and_cleans_up(tmp_path):
    def _factory() -> A1:
        agent, _llm = _make_lightweight_a1(
            [
                (
                    "<think>Ask approval.</think>"
                    '<tool_call>{"name":"EnterPlanMode","arguments":{"approval_id":"apr-cancel",'
                    '"summary":"Wait for user.","steps":[{"title":"Heavy step","status":"pending"}]}}</tool_call>'
                ),
            ],
        )
        return agent

    with _running_runtime_and_fusion(_factory, tmp_path=tmp_path) as (fusion, _runtime_url):
        assert fusion.post("/api/v1/sessions", json={"session_id": "sess-cancel"}).status_code == 200

        stream_thread = threading.Thread(
            target=lambda: fusion.post(
                "/api/v1/sessions/sess-cancel/messages",
                json={"message": "Plan analysis", "execution_mode": "plan"},
            ),
            daemon=True,
        )
        stream_thread.start()

        assert _wait_until(
            lambda: (
                fusion.get("/api/v1/sessions/sess-cancel/plan-approval").json()["approval"].get("status") == "pending"
            )
        )
        run_id = fusion.get("/api/v1/sessions/sess-cancel/plan-approval").json()["approval"]["run_id"]

        cancel_resp = fusion.post(f"/api/v1/sessions/sess-cancel/runs/{run_id}/cancel")
        assert cancel_resp.status_code == 202
        assert cancel_resp.json()["accepted"] is True

        stream_thread.join(timeout=5.0)
        assert not stream_thread.is_alive()

        assert _wait_until(
            lambda: fusion.get(f"/api/v1/sessions/sess-cancel/runs/{run_id}").json()["run"]["status"] == "cancelled"
        )
        approval = fusion.get("/api/v1/sessions/sess-cancel/plan-approval").json()["approval"]
        assert approval["status"] == "cancelled"


def test_plan_approval_timeout_expires_cleanly_without_hanging(tmp_path):
    def _factory() -> A1:
        agent, _llm = _make_lightweight_a1(
            [
                (
                    "<think>Ask approval.</think>"
                    '<tool_call>{"name":"EnterPlanMode","arguments":{"approval_id":"apr-timeout",'
                    '"summary":"Wait briefly.","steps":[{"title":"Step","status":"pending"}]}}</tool_call>'
                ),
            ],
            timeout_seconds=0.15,
        )
        return agent

    with _running_runtime_and_fusion(_factory, tmp_path=tmp_path) as (fusion, _runtime_url):
        assert fusion.post("/api/v1/sessions", json={"session_id": "sess-timeout"}).status_code == 200

        resp = fusion.post(
            "/api/v1/sessions/sess-timeout/messages",
            json={"message": "Plan analysis", "execution_mode": "plan"},
        )
        assert resp.status_code == 200
        assert "plan_approval_timeout" in resp.text
        approval = fusion.get("/api/v1/sessions/sess-timeout/plan-approval").json()["approval"]
        assert approval["status"] == "expired"
        runs = fusion.get("/api/v1/sessions/sess-timeout/runs").json()["runs"]
        assert runs[0]["status"] == "failed"
