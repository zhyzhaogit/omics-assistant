from __future__ import annotations

import json
import os
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

from biomni.agent import a1 as a1_module
from biomni.agent.executor_client import ExecutorClient
from biomni.agent.failure_tracker import FailureTracker
from biomni.agent.runtime_adapter import BiomniRuntimeAdapter
from biomni.agent.runtime_factory import A1RuntimeConfig
from langchain_core.messages import AIMessage
from services.biomni_runtime.app import main as runtime_main


def test_runtime_adapter_cancel_during_exception_does_not_crash_or_record_failure():
    tracker = FailureTracker()
    adapter_holder: dict[str, BiomniRuntimeAdapter] = {}

    class FailingOnCancelA1:
        def go_stream(self, prompt):
            adapter_holder["adapter"]._cancel_event.set()
            raise RuntimeError("interrupted mid-call")

    adapter = BiomniRuntimeAdapter(
        a1_factory=FailingOnCancelA1,
        session_id="sess-cancel-exc",
        run_id="run-cancel-exc",
        failure_tracker=tracker,
    )
    adapter_holder["adapter"] = adapter

    events = list(adapter.stream_message("hello"))
    error_codes = [e.metadata.get("error_code") for e in events if e.type == "error"]
    done = next(e for e in events if e.type == "done")

    assert error_codes == ["run_cancelled"]
    assert done.metadata.get("ok") is False
    assert tracker._counts == {}


def test_delegation_timeout_propagates_and_skips_local_run_with_timeout(monkeypatch, tmp_path):
    seen_timeout = {}

    class FakeDelegatedA1:
        timeout_seconds = 600

        def _delegating_runner(self, language, profile_id):
            return lambda code: "ok"

        def go_stream(self, prompt):
            seen_timeout["a1_timeout_seconds"] = self.timeout_seconds
            yield {"output": "<solution>done</solution>"}

    adapter = BiomniRuntimeAdapter(
        a1_factory=FakeDelegatedA1,
        session_id="sess-timeout",
        run_id="run-timeout",
        workspace_path=str(tmp_path),
        executor_client=object(),
        executor_timeout_seconds=17,
    )
    events = list(adapter.stream_message("compute"))
    assert any(e.type == "done" for e in events)
    assert seen_timeout["a1_timeout_seconds"] == 17

    monkeypatch.setenv("BIOMNI_EXECUTOR_TIMEOUT_SECONDS", "23")
    monkeypatch.setenv("BIOMNI_TIMEOUT_SECONDS", "600")
    assert A1RuntimeConfig.from_env().timeout_seconds == 23

    # Verify _execute_graph_step skips run_with_timeout and before_python when delegating
    def fail_run_with_timeout(*args, **kwargs):
        raise AssertionError("run_with_timeout must not wrap delegated execution")

    monkeypatch.setattr(a1_module, "run_with_timeout", fail_run_with_timeout)
    fake_self = SimpleNamespace(
        executor_client=object(),
        delegate_execution=True,
        session_workspace_path=str(tmp_path),
        timeout_seconds=17,
        run_id="run-timeout",
        _execution_rounds=1,
        _delegating_runner=lambda lang, profile: (lambda code: "delegated output"),
        _clear_execution_plots=lambda: (_ for _ in ()).throw(AssertionError("should not clear local plots")),
        _inject_custom_functions_to_repl=lambda: (_ for _ in ()).throw(AssertionError("should not inject local repl")),
    )
    state = {"messages": [AIMessage(content="<execute>print('hi')</execute>")]}
    out_state = a1_module.A1._execute_graph_step(fake_self, state)
    assert "delegated output" in out_state["messages"][-1].content

    # Verify ExecutorClient._default_transport uses timeout_seconds + 10
    urlopen_mock = Mock()
    fake_resp = Mock()
    fake_resp.read.return_value = json.dumps({"exit_code": 0}).encode("utf-8")
    fake_resp.__enter__ = Mock(return_value=fake_resp)
    fake_resp.__exit__ = Mock(return_value=False)
    urlopen_mock.return_value = fake_resp
    monkeypatch.setattr("biomni.agent.executor_client.urllib_request.urlopen", urlopen_mock)

    client = ExecutorClient("http://executor:8010")
    client._default_transport("POST", "http://executor:8010/execute", json={"timeout_seconds": 17})
    assert urlopen_mock.call_args.kwargs["timeout"] == 27


def test_delegated_execute_node_does_not_call_os_chdir(monkeypatch, tmp_path):
    agent = object.__new__(a1_module.A1)
    agent.path = str(tmp_path)
    agent.module2api = {}
    agent.data_lake_dict = {}
    agent.library_content_dict = {}
    agent.executor_client = object()
    agent.delegate_execution = True
    agent.session_workspace_path = str(tmp_path)
    agent.execution_mode = "run"
    agent.timeout_seconds = 10
    agent._generate_system_prompt = lambda **kwargs: "system"

    called = {"executed": False}
    agent._execute_graph_step = lambda state: (called.__setitem__("executed", True) or state)

    monkeypatch.setattr(os, "chdir", lambda _path: (_ for _ in ()).throw(AssertionError("os.chdir called")))

    agent.configure()
    agent_state = {"messages": [AIMessage(content="<execute>print(1)</execute>")]}
    agent.app.nodes["execute"].invoke(agent_state)
    assert called["executed"] is True
    assert agent_state["messages"]


def test_environment_inventory_probe_retries_and_never_caches_none(monkeypatch):
    monkeypatch.setattr(runtime_main, "_available_libraries", {})
    monkeypatch.setattr(runtime_main, "_environment_probe_in_flight", False)
    monkeypatch.setattr(runtime_main, "_environment_lock", threading.Lock())

    # First batch: all 3 attempts fail -> cache must stay empty (no None stored)
    attempts = {"count": 0}
    done = threading.Event()

    def always_fail():
        attempts["count"] += 1
        if attempts["count"] >= 3:
            done.set()
        return None

    monkeypatch.setattr(runtime_main, "_fetch_available_libraries", always_fail)
    runtime_main._start_environment_inventory_thread(max_attempts=3, retry_delay_seconds=0.0)
    assert done.wait(timeout=5)
    deadline = time.monotonic() + 2.0
    while runtime_main._environment_probe_in_flight and time.monotonic() < deadline:
        time.sleep(0.01)

    assert "value" not in runtime_main._available_libraries
    assert attempts["count"] == 3

    # Subsequent trigger retries lazily and succeeds on 2nd attempt
    results = iter([None, frozenset({"numpy", "pandas"})])
    succeeded = threading.Event()

    def flaky_then_ok():
        val = next(results)
        if val is not None:
            succeeded.set()
        return val

    monkeypatch.setattr(runtime_main, "_fetch_available_libraries", flaky_then_ok)
    runtime_main._start_environment_inventory_thread(max_attempts=3, retry_delay_seconds=0.0)
    assert succeeded.wait(timeout=5)
    deadline = time.monotonic() + 2.0
    while "value" not in runtime_main._available_libraries and time.monotonic() < deadline:
        time.sleep(0.01)

    assert runtime_main._available_libraries["value"] == frozenset({"numpy", "pandas"})
