from __future__ import annotations

import json
import threading
import time
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock
from urllib.error import HTTPError

import pytest
from biomni.agent.a1 import A1
from biomni.agent.events import enter_plan_mode
from biomni.agent.executor_client import ExecutorClient
from biomni.agent.plan_approval import PlanApprovalGate
from biomni.agent.plan_tools import extract_plan_tool_call, format_plan_tool_contract, parse_package_install_request
from biomni.agent.runtime_adapter import BiomniRuntimeAdapter
from fastapi.testclient import TestClient
from services.biomni_runtime.app.execution_bridge import instrument_a1_execution
from services.biomni_runtime.app.main import create_app as create_runtime_app
from services.biomni_runtime.app.provenance import RunProvenanceTracker


class _ScriptedLLM:
    def __init__(self, responses: list[str]) -> None:
        self._responses = list(responses)
        self.calls: list[list[Any]] = []

    def invoke(self, messages: list[Any]) -> SimpleNamespace:
        self.calls.append(list(messages))
        if not self._responses:
            raise AssertionError("Unexpected extra LLM invocation")
        return SimpleNamespace(
            content=self._responses.pop(0),
            usage_metadata={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
        )


def _make_lightweight_a1(
    responses: list[str],
    *,
    executor_client: Any = None,
    env_id: str | None = "proj-alpha",
    timeout_seconds: float | None = None,
) -> tuple[A1, _ScriptedLLM]:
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
    agent.executor_client = executor_client
    agent.env_id = env_id
    agent._plan_approval_gate = PlanApprovalGate()
    agent._cancel_event = threading.Event()
    agent.configure(self_critic=False)
    if timeout_seconds is not None:
        agent._plan_approval_timeout_seconds = timeout_seconds
    return agent, llm


def test_plan_tool_contract_mentions_request_package_install_and_bans_execute_install():
    contract = format_plan_tool_contract()
    assert "RequestPackageInstall" in contract
    assert "pip install" in contract
    assert "uv pip install" in contract
    assert "conda install" in contract
    assert "install.packages()" in contract
    assert "BiocManager::install()" in contract


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            '<tool_call>{"name":"RequestPackageInstall","arguments":{"ecosystem":"python",'
            '"packages":["humanize>=4.0","pandas[excel]==2.2.3"],"reason":"Formatting","source":"pypi"}}</tool_call>',
            {
                "ecosystem": "python",
                "packages": ["humanize>=4.0", "pandas[excel]==2.2.3"],
                "source": "pypi",
                "reason": "Formatting",
            },
        ),
        (
            '<tool_call>{"name":"RequestPackageInstall","arguments":{"ecosystem":"r",'
            '"packages":["pheatmap","DESeq2"],"source":"bioconductor","reason":"Heatmap"}}</tool_call>',
            {
                "ecosystem": "r",
                "packages": ["pheatmap", "DESeq2"],
                "source": "bioconductor",
                "reason": "Heatmap",
            },
        ),
    ],
)
def test_parse_package_install_request_accepts_valid_specs(raw: str, expected: dict[str, Any]):
    call = extract_plan_tool_call(raw)
    assert call is not None
    assert parse_package_install_request(call) == expected


@pytest.mark.parametrize(
    "args",
    [
        {"ecosystem": "node", "packages": ["lodash"]},
        {"ecosystem": "python", "packages": []},
        {"ecosystem": "python", "packages": [f"pkg{i}" for i in range(21)]},
        {"ecosystem": "python", "packages": ["-e"]},
        {"ecosystem": "python", "packages": ["https://evil.example/pkg.whl"]},
        {"ecosystem": "python", "packages": ["git+https://github.com/a/b.git"]},
        {"ecosystem": "python", "packages": ["file:///tmp/pkg"]},
        {"ecosystem": "python", "packages": ["../secret"]},
        {"ecosystem": "python", "packages": ["numpy; rm -rf /"]},
        {"ecosystem": "python", "packages": ["numpy"], "source": "cran"},
        {"ecosystem": "r", "packages": ["devtools::install_github('a/b')"]},
        {"ecosystem": "r", "packages": ["../bad"]},
        {"ecosystem": "r", "packages": ["ggplot2"], "source": "pypi"},
    ],
)
def test_parse_package_install_request_rejects_invalid_specs(args: dict[str, Any]):
    call = extract_plan_tool_call(json.dumps({"name": "RequestPackageInstall", "arguments": args}))
    assert call is not None
    with pytest.raises(ValueError):
        parse_package_install_request(call)


def test_executor_client_env_id_omission_and_package_endpoints(monkeypatch):
    calls: list[tuple[str, str, dict[str, Any] | None]] = []

    def fake_transport(method: str, url: str, *, json: dict[str, Any] | None = None):
        calls.append((method, url, json))
        if method == "GET":
            return {"env_id": "proj/a", "python": {"packages": []}, "r": {"packages": []}}
        if method == "POST" and url.endswith("/execute"):
            return {"language": "python", "stdout": "ok", "stderr": "", "exit_code": 0}
        if method == "POST" and url.endswith("/packages"):
            return {"ok": True, "installed": [{"name": "humanize", "version": "4.10.0"}]}
        return {"cleared": True, "workers_recycled": 1}

    stream_payloads: list[dict[str, Any] | None] = []

    def fake_stream(method: str, url: str, *, json: dict[str, Any] | None = None):
        stream_payloads.append(json)
        yield {"type": "execution_completed", "content": None, "metadata": {"exit_code": 0}}

    client = ExecutorClient("http://executor:8010", transport=fake_transport, stream_transport=fake_stream)

    # env_id omitted when None
    client.execute(language="python", code="1+1", workspace_path="/ws", timeout_seconds=10)
    list(client.stream_execute(language="python", code="1+1", workspace_path="/ws", timeout_seconds=10))
    assert "env_id" not in calls[0][2]
    assert "env_id" not in stream_payloads[0]

    # env_id included when truthy
    client.execute(language="python", code="1+1", workspace_path="/ws", timeout_seconds=10, env_id="proj-1")
    list(client.stream_execute(language="python", code="1+1", workspace_path="/ws", timeout_seconds=10, env_id="proj-1"))
    assert calls[1][2]["env_id"] == "proj-1"
    assert stream_payloads[1]["env_id"] == "proj-1"

    # package endpoints URL-encode env_id and ecosystem
    client.list_project_packages("proj/a")
    assert calls[2] == ("GET", "http://executor:8010/envs/proj%2Fa/packages", None)

    client.install_project_packages("proj/a", ecosystem="r", packages=["pheatmap"], source="cran", timeout_seconds=120)
    assert calls[3] == (
        "POST",
        "http://executor:8010/envs/proj%2Fa/packages",
        {"ecosystem": "r", "packages": ["pheatmap"], "timeout_seconds": 120, "source": "cran"},
    )

    client.reset_project_packages("proj/a", ecosystem="python")
    assert calls[4] == ("DELETE", "http://executor:8010/envs/proj%2Fa/packages?ecosystem=python", None)

    # Verify real default HTTP transport uses timeout_seconds + 30 for install
    urlopen_mock = Mock()
    fake_resp = Mock()
    fake_resp.read.return_value = json.dumps({"ok": True}).encode("utf-8")
    fake_resp.__enter__ = Mock(return_value=fake_resp)
    fake_resp.__exit__ = Mock(return_value=False)
    urlopen_mock.return_value = fake_resp
    monkeypatch.setattr("biomni.agent.executor_client.urllib_request.urlopen", urlopen_mock)

    default_client = ExecutorClient("http://executor:8010")
    default_client.install_project_packages("proj-1", ecosystem="python", packages=["tabulate"], timeout_seconds=90)
    assert urlopen_mock.call_args.kwargs["timeout"] == 120


def test_enter_plan_mode_event_and_adapter_forward_approval_kind_and_package_request():
    pkg_req = {
        "ecosystem": "python",
        "packages": ["humanize"],
        "source": "pypi",
        "reason": "Human-readable sizes",
        "env_id": "proj-1",
    }
    evt = enter_plan_mode(
        summary="Install humanize",
        steps=[{"title": "Install humanize", "status": "pending"}],
        approval_id="apr-pkg-1",
        approval_kind="package_install",
        package_request=pkg_req,
    )
    assert evt.metadata["approval_kind"] == "package_install"
    assert evt.metadata["package_request"] == pkg_req

    default_evt = enter_plan_mode(summary="Plan", steps=[], approval_id="apr-plan-1")
    assert default_evt.metadata["approval_kind"] == "plan"
    assert "package_request" not in default_evt.metadata

    class FakeA1:
        def go_stream_events(self, prompt):
            yield {
                "type": "enter_plan_mode",
                "content": "Install humanize",
                "metadata": {
                    "approval_id": "apr-pkg-2",
                    "approval_kind": "package_install",
                    "package_request": pkg_req,
                    "steps": [{"title": "Install humanize", "status": "pending"}],
                },
            }

    adapter = BiomniRuntimeAdapter(a1_factory=FakeA1, session_id="sess-1", run_id="run-1")
    events = list(adapter.stream_message("analyze"))
    emitted = next(e for e in events if e.type == "enter_plan_mode")
    assert emitted.metadata["approval_kind"] == "package_install"
    assert emitted.metadata["package_request"] == pkg_req


def test_runtime_adapter_and_execution_bridge_propagate_env_id_and_overlay_note(tmp_path):
    seen_prompts: list[str] = []
    seen_stream_kwargs: list[dict[str, Any]] = []

    class FakeExecutor:
        def list_project_packages(self, env_id: str) -> dict[str, Any]:
            assert env_id == "proj-overlay"
            return {
                "env_id": env_id,
                "python": {"packages": [{"name": "humanize", "version": "4.10.0", "requested": True}]},
                "r": {"packages": [{"name": "pheatmap", "version": "1.0.12", "requested": True}]},
            }

        def stream_execute(self, **kwargs):
            seen_stream_kwargs.append(dict(kwargs))
            yield {"type": "execution_started", "content": kwargs["code"], "metadata": {"run_id": kwargs["run_id"]}}
            yield {"type": "execution_stdout", "content": "42\n", "metadata": {"run_id": kwargs["run_id"]}}
            yield {
                "type": "execution_completed",
                "content": None,
                "metadata": {
                    "run_id": kwargs["run_id"],
                    "exit_code": 0,
                    "timed_out": False,
                    "cancelled": False,
                },
            }

    class FakeDelegatedA1:
        def _delegating_runner(self, language: str, profile_id: str):
            raise AssertionError("should be wrapped by execution_bridge")

        def go_stream(self, prompt: str):
            seen_prompts.append(prompt)
            runner = self._delegating_runner("python", "python-general")
            runner("print(42)")
            yield {"output": "<solution>done</solution>"}

    def factory():
        return instrument_a1_execution(FakeDelegatedA1())

    adapter = BiomniRuntimeAdapter(
        a1_factory=factory,
        session_id="sess-env",
        run_id="run-1",
        workspace_path=str(tmp_path),
        executor_client=FakeExecutor(),
    )
    list(adapter.stream_message("check", task_context={"project_id": "proj-overlay"}))
    assert seen_stream_kwargs[0]["env_id"] == "proj-overlay"
    assert "humanize==4.10.0" in seen_prompts[0]
    assert "pheatmap (1.0.12)" in seen_prompts[0]
    assert "RequestPackageInstall" in seen_prompts[0]

    # Reset cleanly on next run without project_id/env_id
    adapter.bind_run("run-2")
    list(adapter.stream_message("check again", task_context=None))
    assert seen_stream_kwargs[1]["env_id"] is None
    assert adapter.a1.env_id is None


def test_hitl_package_install_approve_streams_started_before_blocking_and_resumes():
    install_entered = threading.Event()
    allow_install_finish = threading.Event()
    install_calls: list[dict[str, Any]] = []
    changed_envs: list[str] = []

    class BlockingExecutor:
        def install_project_packages(self, env_id, *, ecosystem, packages, source=None, timeout_seconds=300):
            install_calls.append(
                {
                    "env_id": env_id,
                    "ecosystem": ecosystem,
                    "packages": packages,
                    "source": source,
                }
            )
            install_entered.set()
            assert allow_install_finish.wait(timeout=3.0)
            return {
                "ok": True,
                "installed": [{"name": "humanize", "version": "4.10.0", "requested": True}],
                "stderr": "",
                "duration_seconds": 0.4,
                "error": None,
            }

    agent, llm = _make_lightweight_a1(
        [
            (
                "<think>Need humanize.</think>"
                '<tool_call>{"name":"RequestPackageInstall","arguments":{"approval_id":"apr-inst-1",'
                '"ecosystem":"python","packages":["humanize"],"source":"pypi",'
                '"reason":"Format byte counts nicely."}}</tool_call>'
            ),
            "<think>humanize is now installed.</think><solution>Used humanize successfully.</solution>",
        ],
        executor_client=BlockingExecutor(),
        env_id="proj-alpha",
    )
    agent._on_project_env_changed = changed_envs.append

    events: list[dict[str, Any]] = []
    events_lock = threading.Lock()
    stream_done = threading.Event()

    def _consume():
        for evt in agent.go_stream_events("format bytes"):
            with events_lock:
                events.append(evt)
        stream_done.set()

    worker = threading.Thread(target=_consume, daemon=True)
    worker.start()

    # Wait until enter_plan_mode is emitted
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        with events_lock:
            if any(e.get("type") == "enter_plan_mode" for e in events):
                break
        time.sleep(0.01)

    with events_lock:
        approval_evt = next(e for e in events if e.get("type") == "enter_plan_mode")
    assert approval_evt["metadata"]["approval_kind"] == "package_install"
    assert approval_evt["metadata"]["package_request"] == {
        "ecosystem": "python",
        "packages": ["humanize"],
        "source": "pypi",
        "reason": "Format byte counts nicely.",
        "env_id": "proj-alpha",
    }
    assert install_calls == []

    # Approve and confirm package_install_started arrives BEFORE install finishes!
    assert agent._plan_approval_gate.resolve("apr-inst-1", "approve") is True
    assert install_entered.wait(timeout=3.0)

    deadline = time.monotonic() + 2.0
    started_evt = None
    while time.monotonic() < deadline:
        with events_lock:
            started_evt = next(
                (e for e in events if e.get("metadata", {}).get("phase") == "package_install_started"),
                None,
            )
            if started_evt is not None:
                break
        time.sleep(0.01)
    assert started_evt is not None
    assert started_evt["metadata"]["approval_id"] == "apr-inst-1"
    assert started_evt["metadata"]["ecosystem"] == "python"
    assert started_evt["metadata"]["packages"] == ["humanize"]
    assert started_evt["metadata"]["env_id"] == "proj-alpha"
    # Install is still blocked, so completed must NOT be emitted yet
    with events_lock:
        assert not any(e.get("metadata", {}).get("phase") == "package_install_completed" for e in events)

    allow_install_finish.set()
    assert stream_done.wait(timeout=3.0)
    worker.join(timeout=2.0)

    assert install_calls == [
        {"env_id": "proj-alpha", "ecosystem": "python", "packages": ["humanize"], "source": "pypi"}
    ]
    assert changed_envs == ["proj-alpha"]
    with events_lock:
        completed_evt = next(e for e in events if e.get("metadata", {}).get("phase") == "package_install_completed")
    assert completed_evt["metadata"]["ok"] is True
    assert completed_evt["metadata"]["installed"] == [{"name": "humanize", "version": "4.10.0", "requested": True}]
    assert completed_evt["metadata"]["duration_seconds"] == 0.4
    assert completed_evt["metadata"]["error"] is None
    # Verify A1 saw installed summary on second LLM turn and resumed in-place
    second_turn_texts = [str(getattr(m, "content", "")) for m in llm.calls[1]]
    assert any("humanize==4.10.0" in t for t in second_turn_texts)
    assert any("Used humanize successfully." in str(e.get("output", "")) for e in events)


def test_hitl_package_install_reject_and_edit_and_resume_do_not_install():
    install_called = False

    class NeverInstallExecutor:
        def install_project_packages(self, *args, **kwargs):
            nonlocal install_called
            install_called = True
            raise AssertionError("install_project_packages must not be called")

    # Reject
    reject_agent, _ = _make_lightweight_a1(
        [
            '<tool_call>{"name":"RequestPackageInstall","arguments":{"approval_id":"apr-rej",'
            '"ecosystem":"r","packages":["pheatmap"],"source":"cran","reason":"Plot"}}</tool_call>',
            "<solution>Should not run.</solution>",
        ],
        executor_client=NeverInstallExecutor(),
        env_id="proj-alpha",
    )
    rej_events: list[dict[str, Any]] = []
    rej_thread = threading.Thread(target=lambda: rej_events.extend(reject_agent.go_stream_events("plot")), daemon=True)
    rej_thread.start()
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline and not any(e.get("type") == "enter_plan_mode" for e in rej_events):
        time.sleep(0.01)
    assert reject_agent._plan_approval_gate.resolve("apr-rej", "reject", feedback="Use base R heatmap") is True
    rej_thread.join(timeout=3.0)
    assert not install_called
    rej_trace = next(e for e in rej_events if e.get("metadata", {}).get("phase") == "plan_rejected_terminated")
    assert rej_trace["content"] == "Use base R heatmap"

    # edit_and_resume
    edit_agent, edit_llm = _make_lightweight_a1(
        [
            '<tool_call>{"name":"RequestPackageInstall","arguments":{"approval_id":"apr-edit",'
            '"ecosystem":"python","packages":["seaborn"],"source":"pypi","reason":"Plot"}}</tool_call>',
            "<solution>Used matplotlib instead.</solution>",
        ],
        executor_client=NeverInstallExecutor(),
        env_id="proj-alpha",
    )
    edit_events: list[dict[str, Any]] = []
    edit_thread = threading.Thread(target=lambda: edit_events.extend(edit_agent.go_stream_events("plot")), daemon=True)
    edit_thread.start()
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline and not any(e.get("type") == "enter_plan_mode" for e in edit_events):
        time.sleep(0.01)
    assert (
        edit_agent._plan_approval_gate.resolve("apr-edit", "edit_and_resume", feedback="Use matplotlib only")
        is True
    )
    edit_thread.join(timeout=3.0)
    assert not install_called
    second_turn = [str(getattr(m, "content", "")) for m in edit_llm.calls[1]]
    assert any("Use matplotlib only" in t for t in second_turn)


def test_hitl_package_install_invalid_call_and_http_error_recover_gracefully():
    class FailingExecutor:
        def install_project_packages(self, *args, **kwargs):
            raise HTTPError(
                "http://executor:8010/envs/proj-alpha/packages",
                507,
                "Insufficient Storage",
                {},
                None,
            )

    agent, llm = _make_lightweight_a1(
        [
            '<tool_call>{"name":"RequestPackageInstall","arguments":{"ecosystem":"python","packages":["https://evil/x.whl"]}}</tool_call>',
            '<tool_call>{"name":"RequestPackageInstall","arguments":{"approval_id":"apr-fail","ecosystem":"python","packages":["scipy"],"source":"pypi","reason":"Stats"}}</tool_call>',
            "<solution>Reported disk quota failure.</solution>",
        ],
        executor_client=FailingExecutor(),
        env_id="proj-alpha",
    )
    events: list[dict[str, Any]] = []
    thread = threading.Thread(target=lambda: events.extend(agent.go_stream_events("stats")), daemon=True)
    thread.start()
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline and not any(e.get("type") == "enter_plan_mode" for e in events):
        time.sleep(0.01)
    first_retry = [str(getattr(m, "content", "")) for m in llm.calls[1]]
    assert any("Invalid RequestPackageInstall tool call" in t for t in first_retry)

    assert agent._plan_approval_gate.resolve("apr-fail", "approve") is True
    thread.join(timeout=3.0)
    completed = next(e for e in events if e.get("metadata", {}).get("phase") == "package_install_completed")
    assert completed["metadata"]["ok"] is False
    assert "507" in str(completed["metadata"]["error"])
    third_turn = [str(getattr(m, "content", "")) for m in llm.calls[2]]
    assert any("installation failed" in t.lower() for t in third_turn)


def test_runtime_provenance_records_and_refreshes_project_env_on_install():
    snapshots = [
        {"env_id": "proj-1", "python": {"packages": [], "generation": 0}, "r": {"packages": [], "generation": 0}},
        {
            "env_id": "proj-1",
            "python": {
                "packages": [{"name": "humanize", "version": "4.10.0", "requested": True}],
                "generation": 1,
            },
            "r": {"packages": [], "generation": 0},
        },
    ]
    fetch_count = {"n": 0}

    class FakeExecutor:
        def list_project_packages(self, env_id: str) -> dict[str, Any]:
            assert env_id == "proj-1"
            idx = min(fetch_count["n"], len(snapshots) - 1)
            fetch_count["n"] += 1
            return snapshots[idx]

    tracker = RunProvenanceTracker(environment={"python": "3.11"})

    class FakeAdapter:
        def __init__(self) -> None:
            self.executor_client = FakeExecutor()
            self._runtime_provenance_tracker = tracker

        def stream_message(self, message, *, files=None, history=None, task_context=None, execution_mode="run"):
            # Simulate mid-run HITL install updating provenance via hook
            self._on_project_env_changed("proj-1")
            from biomni.agent.events import AgentEvent

            yield AgentEvent(type="done", metadata={"ok": True})

    client = TestClient(create_runtime_app(adapter_factory=lambda **_kwargs: FakeAdapter()))
    client.post("/sessions", json={"session_id": "sess-prov"})
    resp = client.post(
        "/sessions/sess-prov/messages/stream",
        json={"message": "hello", "task_context": {"env_id": "proj-1"}},
    )
    assert resp.status_code == 200
    assert fetch_count["n"] >= 2
    assert '"project_env"' in resp.text
    assert '"humanize"' in resp.text
    assert '"generation": 1' in resp.text
