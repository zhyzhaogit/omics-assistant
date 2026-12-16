import hashlib
import inspect
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from services.biomni_runtime.app import main
from services.biomni_runtime.app import provenance as provenance_module
from services.biomni_runtime.app.provenance import (
    RunProvenanceTracker,
    instrument_a1_retrieval,
    instrument_a1_runtime_policy,
    runtime_environment_identity,
)


class _Loader:
    def __init__(self, directory: Path, document: dict):
        self.know_how_dir = str(directory)
        self.documents = {document["id"]: document}

    def get_document_by_id(self, doc_id):
        return self.documents.get(doc_id)


def _agent(tmp_path: Path):
    path = tmp_path / "skill.md"
    raw = "# Trusted skill\n\nsecret-free guidance\n"
    path.write_text(raw)
    content = "# Trusted skill\n\nsecret-free guidance"
    document = {
        "id": "skill",
        "name": "Trusted skill",
        "content": raw,
        "content_without_metadata": content,
        "filepath": str(path),
    }

    class Agent:
        def __init__(self):
            self.calls = 0
            self.know_how_loader = _Loader(tmp_path, document)
            self.selection = {
                "tools": [],
                "data_lake": [],
                "libraries": [],
                "know_how": [{"id": "skill", "name": "Trusted skill", "content": content}],
            }

        def _prepare_resources_for_retrieval(self, prompt):
            self.calls += 1
            return self.selection

    return Agent(), content


def test_retrieval_wrapper_calls_original_once_returns_identity_and_records_content_hash(tmp_path):
    agent, content = _agent(tmp_path)
    tracker = RunProvenanceTracker(environment={"model": {"provider": "test", "model": "model"}})
    tracker.bind_run("run-1")
    instrument_a1_retrieval(agent, tracker)
    instrument_a1_retrieval(agent, tracker)

    selected = agent._prepare_resources_for_retrieval("do not persist this prompt token=secret")
    snapshot = tracker.snapshot()

    assert agent.calls == 1
    assert selected is agent.selection
    assert selected["know_how"][0]["content"] == content
    assert snapshot["retrieval"] == {
        "status": "known",
        "skills": [
            {
                "id": "skill",
                "name": "Trusted skill",
                "content_sha256": hashlib.sha256(content.encode()).hexdigest(),
                "document_sha256": hashlib.sha256((tmp_path / "skill.md").read_bytes()).hexdigest(),
                "source_status": "not_reported",
            }
        ],
    }
    serialized = json.dumps(snapshot)
    assert "do not persist" not in serialized
    assert "token=secret" not in serialized
    assert "secret-free guidance" not in serialized


def test_retrieval_provenance_is_cleared_between_runs(tmp_path):
    agent, _ = _agent(tmp_path)
    tracker = RunProvenanceTracker(environment={})
    instrument_a1_retrieval(agent, tracker)
    tracker.bind_run("run-1")
    agent._prepare_resources_for_retrieval("first")
    assert tracker.snapshot()["retrieval"]["skills"]

    tracker.bind_run("run-2")

    assert tracker.snapshot()["run_id"] == "run-2"
    assert tracker.snapshot()["retrieval"] == {
        "status": "not_reported",
        "reason": "retrieval_hook_not_called",
        "skills": [],
    }


def test_default_environment_refreshes_per_run_without_mutating_prior_snapshot(monkeypatch):
    environments = iter(({"marker": "first"}, {"marker": "second"}))
    monkeypatch.setattr(provenance_module, "runtime_environment_identity", lambda: next(environments))
    tracker = RunProvenanceTracker()

    tracker.bind_run("run-1")
    first = tracker.snapshot()
    tracker.bind_run("run-2")
    second = tracker.snapshot()

    assert first["run_id"] == "run-1"
    assert first["environment"] == {"marker": "first"}
    assert second["run_id"] == "run-2"
    assert second["environment"] == {"marker": "second"}
    assert first["environment"] == {"marker": "first"}


def test_missing_hook_and_hook_error_are_reported_without_exception_text():
    class Missing:
        pass

    missing = RunProvenanceTracker(environment={})
    missing.bind_run("missing")
    instrument_a1_retrieval(Missing(), missing)
    assert missing.snapshot()["retrieval"]["reason"] == "retrieval_hook_unavailable"

    class Failing:
        def _prepare_resources_for_retrieval(self, _prompt):
            raise RuntimeError("api_key=must-not-leak")

    failing = Failing()
    tracker = RunProvenanceTracker(environment={})
    tracker.bind_run("failed")
    instrument_a1_retrieval(failing, tracker)
    with pytest.raises(RuntimeError, match="must-not-leak"):
        failing._prepare_resources_for_retrieval("prompt")
    serialized = json.dumps(tracker.snapshot())
    assert tracker.snapshot()["retrieval"]["reason"] == "retrieval_hook_error"
    assert "must-not-leak" not in serialized


def test_unsupported_result_and_capture_error_do_not_change_original_behavior(tmp_path, monkeypatch):
    agent, _ = _agent(tmp_path)
    tracker = RunProvenanceTracker(environment={})
    tracker.bind_run("unsupported")
    agent.selection = None
    instrument_a1_retrieval(agent, tracker)
    assert agent._prepare_resources_for_retrieval("query") is None
    assert tracker.snapshot()["retrieval"]["reason"] == "unsupported_retrieval_result"

    agent2, _ = _agent(tmp_path)
    tracker2 = RunProvenanceTracker(environment={})
    tracker2.bind_run("capture-error")
    instrument_a1_retrieval(agent2, tracker2)
    expected = agent2.selection
    monkeypatch.setattr(tracker2, "record_selection", lambda *_args: (_ for _ in ()).throw(ValueError("boom")))
    assert agent2._prepare_resources_for_retrieval("query") is expected
    assert agent2.calls == 1
    assert tracker2.snapshot()["retrieval"]["reason"] == "provenance_capture_error"


def test_trusted_catalog_source_is_attached_only_when_installed_bytes_match(tmp_path):
    agent, _ = _agent(tmp_path)
    document_sha256 = hashlib.sha256((tmp_path / "skill.md").read_bytes()).hexdigest()
    (tmp_path / "catalog.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "installation_mode": "documents_only",
                "documents": [
                    {
                        "id": "skill",
                        "path": "skill.md",
                        "sha256": document_sha256,
                        "source": {"path": "library/skill.md", "sha256": "c" * 64},
                        "license": {"status": "declared", "declaration": "Apache-2.0"},
                        "status": "readable_only",
                        "references": [],
                    }
                ],
            }
        )
    )
    tracker = RunProvenanceTracker(environment={})
    tracker.bind_run("run-catalog")
    instrument_a1_retrieval(agent, tracker)

    agent._prepare_resources_for_retrieval("query")

    skill = tracker.snapshot()["retrieval"]["skills"][0]
    assert skill["source_status"] == "known"
    assert skill["source"] == {"path": "library/skill.md", "sha256": "c" * 64}
    # audit_catalog derives the installed document's actual declaration; it does
    # not trust a stale manifest license field.
    assert skill["license"] == {"status": "unknown", "declaration": None}


def test_runtime_factory_wraps_real_a1_hook_and_emits_one_provenance_trace(monkeypatch, tmp_path):
    agent, _ = _agent(tmp_path)
    prompts = []

    def go_stream(prompt, *, history=None):
        prompts.append(prompt)
        agent._prepare_resources_for_retrieval(prompt)
        yield {"output": "<solution>done</solution>"}

    agent.go_stream = go_stream
    monkeypatch.setattr(main, "create_a1_factory", lambda **_kwargs: lambda: agent)
    monkeypatch.setattr(main, "_start_environment_inventory_thread", lambda: None)
    client = TestClient(main.create_app())
    client.post("/sessions", json={"session_id": "sess-1"})

    response = client.post(
        "/sessions/sess-1/messages/stream",
        json={"message": "hello", "run_id": "run-1"},
    )

    assert response.status_code == 200
    assert response.text.count('"phase": "runtime_provenance"') == 1
    assert response.text.index('"phase": "runtime_provenance"') < response.text.index("event: done")
    assert agent.calls == 1
    assert prompts[0].endswith("hello")
    assert "只读文档指导" in prompts[0]
    assert "A/B/C" in prompts[0]
    assert "不猜测分组" in prompts[0]


def test_runtime_policy_preserves_original_result_and_is_wrapped_once():
    class Agent:
        def __init__(self):
            self.prompts = []
            self.result = object()

        def go_stream_events(self, prompt, *, history=None):
            self.prompts.append((prompt, history))
            return self.result

    agent = Agent()
    before = inspect.signature(agent.go_stream_events)
    instrument_a1_runtime_policy(agent)
    instrument_a1_runtime_policy(agent)
    after = inspect.signature(agent.go_stream_events)

    result = agent.go_stream_events("用户请求", history=[{"role": "user", "content": "之前"}])

    assert result is agent.result
    assert after == before
    assert len(agent.prompts) == 1
    assert agent.prompts[0][0].endswith("用户请求")
    assert agent.prompts[0][1] == [{"role": "user", "content": "之前"}]


@pytest.mark.parametrize("method_name", ["go_stream_events", "go_stream"])
def test_runtime_policy_carries_generic_design_guidance_on_each_turn(method_name):
    prompts = []
    history = [{"role": "user", "content": "Use only previously verified metadata."}]

    class Agent:
        pass

    def stream(prompt, *, history=None):
        prompts.append((prompt, history))
        yield {"output": "<solution>Use the executed results.</solution>"}

    agent = Agent()
    setattr(agent, method_name, stream)
    instrument_a1_runtime_policy(agent)
    instrument_a1_runtime_policy(agent)

    for request in ("Analyze the uploaded matrix.", "Continue without new calculations."):
        result = list(getattr(agent, method_name)(request, history=history))
        assert result == [{"output": "<solution>Use the executed results.</solution>"}]
        effective_prompt, forwarded_history = prompts[-1]
        assert forwarded_history is history
        assert effective_prompt.endswith(request)
        assert effective_prompt.count("[平台运行边界]") == 1
        policy = effective_prompt.removesuffix(request)
        assert "已核实元数据" in policy
        assert "不是把所有元数据列都加入模型" in policy
        assert "可估计性" in policy
        assert "排除依据" in policy
        assert "完全混杂" in policy
        assert "实际执行" in policy
        assert "新计算" in policy
        assert "pasilla" not in policy.lower()
        assert "deseq" not in policy.lower()

    assert len(prompts) == 2


def test_environment_inventory_accepts_only_attested_service_identities(monkeypatch, tmp_path):
    inventory = tmp_path / "inventory.json"
    inventory.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "captured_at": "2026-10-19T12:34:56Z",
                "services": {
                    "biomni_runtime": {"image": "runtime:dev", "digest": "runtime:dev"},
                    "executor": {
                        "image": "executor:dev",
                        "digest": "sha256:" + "a" * 64,
                        "identity_kind": "image_id",
                        "python": "3.11.15",
                        "packages_sha256": "b" * 64,
                        "packages": {"pandas": "2.3.3"},
                        "api_key": "must-not-leak",
                    },
                    "executor_r_base": {
                        "digest": "sha256:" + "c" * 64,
                        "identity_kind": "image_id",
                        "r": "4.5.1",
                        "password": "must-not-leak",
                    },
                },
            }
        )
    )
    monkeypatch.setenv("BIOMNI_IMAGE_INVENTORY_PATH", str(inventory))

    environment = runtime_environment_identity()

    assert environment["execution_environments"]["biomni_runtime"] == {"status": "not_reported"}
    assert environment["execution_environments"]["executor"] == {
        "status": "known",
        "digest": "sha256:" + "a" * 64,
        "source": "operator_inventory",
        "captured_at": "2026-10-19T12:34:56Z",
        "live_verified": False,
        "identity_kind": "image_id",
        "name": "executor:dev",
        "packages_sha256": "b" * 64,
        "python": "3.11.15",
    }
    assert environment["execution_environments"]["executor_r_base"] == {
        "status": "known",
        "digest": "sha256:" + "c" * 64,
        "source": "operator_inventory",
        "captured_at": "2026-10-19T12:34:56Z",
        "live_verified": False,
        "identity_kind": "image_id",
        "r": "4.5.1",
    }
    assert "must-not-leak" not in json.dumps(environment)


def test_runtime_identity_includes_service_execution_bridge(monkeypatch):
    before = provenance_module._runtime_code_identity()
    read_bytes = Path.read_bytes

    def changed_bridge(path):
        raw = read_bytes(path)
        return raw + b"\n# changed execution policy\n" if path.name == "execution_bridge.py" else raw

    monkeypatch.setattr(Path, "read_bytes", changed_bridge)

    assert provenance_module._runtime_code_identity() != before


@pytest.mark.parametrize("token_streaming", [False, True])
def test_runtime_rejects_a1_forced_solution_instead_of_publishing_tool_output(monkeypatch, tmp_path, token_streaming):
    class BudgetExhaustedAgent:
        def go_stream(self, prompt, *, history=None):
            self._generate_call_count = 10
            yield {"output": "<observation>Data read; analysis remains pending.</observation>"}
            self._generate_call_count = 11
            if token_streaming:
                yield {"type": "assistant_delta", "content": "<observation>raw data must not be final"}
            yield {"output": "<solution><observation>raw data must not be final</solution>"}
            raise AssertionError("The exhausted stream must not be resumed")

    if token_streaming:
        BudgetExhaustedAgent.go_stream_events = BudgetExhaustedAgent.go_stream

    monkeypatch.setenv("BIOMNI_MAX_GENERATE_CALLS", "10")
    monkeypatch.setattr(main, "create_a1_factory", lambda: BudgetExhaustedAgent)
    monkeypatch.delenv("BIOMNI_EXECUTOR_URL", raising=False)
    client = TestClient(main.create_app())
    client.post("/sessions", json={"session_id": "budget", "workspace_path": str(tmp_path)})

    response = client.post("/sessions/budget/messages/stream", json={"message": "analyze", "run_id": "run-budget"})

    assert response.status_code == 200
    assert "event: tool_result" in response.text
    assert "event: final_answer" not in response.text
    assert "event: assistant_delta" not in response.text
    assert "raw data must not be final" not in response.text
    assert '"error_code": "agent_iteration_limit"' in response.text
    assert response.text.count("event: done") == 1
    assert '"ok": false' in response.text.split("event: done", 1)[1]


def test_runtime_policy_preserves_tenth_generation_solution_and_repeated_calls(monkeypatch):
    monkeypatch.setenv("BIOMNI_MAX_GENERATE_CALLS", "10")

    class Agent:
        def go_stream_events(self, prompt, *, history=None):
            self._generate_call_count = 0
            for count in range(1, 10):
                self._generate_call_count = count
                yield {"output": "<observation>Still working</observation>"}
            self._generate_call_count = 10
            yield {"output": "<solution>A real model answer at the budget boundary</solution>"}

    agent = Agent()
    instrument_a1_runtime_policy(agent)
    instrument_a1_runtime_policy(agent)
    for _ in range(2):
        steps = list(agent.go_stream_events("request"))
        assert len(steps) == 10
        assert steps[-1]["output"].startswith("<solution>A real model answer")


def test_completion_guard_rejects_real_a1_generation_cap(monkeypatch, tmp_path):
    from unittest.mock import MagicMock

    from biomni.agent.a1 import A1
    from langchain_core.messages import AIMessage

    monkeypatch.setenv("BIOMNI_MAX_GENERATE_CALLS", "10")
    agent = A1.__new__(A1)
    agent.module2api = {}
    agent.data_lake_dict = {}
    agent.library_content_dict = {}
    agent.path = str(tmp_path)
    agent.timeout_seconds = 600
    agent._custom_tools = {}
    agent._custom_data = {}
    agent._custom_software = {}
    agent.know_how_loader = MagicMock(documents={})
    agent.use_tool_retriever = False
    agent.llm = MagicMock()
    agent.llm.invoke.return_value = AIMessage(content="<execute>print('inspect data')</execute>")
    agent.configure()

    def observed_execution(state):
        state["messages"].append(AIMessage(content="<observation>" + "still incomplete " * 150 + "</observation>"))
        return state

    agent._execute_graph_step = observed_execution
    monkeypatch.setattr(main, "create_a1_factory", lambda: lambda: agent)
    monkeypatch.delenv("BIOMNI_EXECUTOR_URL", raising=False)
    monkeypatch.setenv("BIOMNI_ENABLE_A1_TOKEN_STREAMING", "false")
    client = TestClient(main.create_app())
    client.post("/sessions", json={"session_id": "real-budget", "workspace_path": str(tmp_path)})

    response = client.post(
        "/sessions/real-budget/messages/stream", json={"message": "analyze", "run_id": "real-budget-run"}
    )

    assert agent.llm.invoke.call_count == 10
    assert agent._generate_call_count == 11
    assert "event: final_answer" not in response.text
    assert '"error_code": "agent_iteration_limit"' in response.text
    assert response.text.count("event: done") == 1
    assert '"ok": false' in response.text.split("event: done", 1)[1]


def test_runtime_can_continue_same_session_after_iteration_limit(monkeypatch, tmp_path):
    class Agent:
        calls = 0

        def go_stream_events(self, prompt, *, history=None):
            self.calls += 1
            self._generate_call_count = 11 if self.calls == 1 else 1
            yield {"output": "<solution>Follow-up completed.</solution>"}

    monkeypatch.setenv("BIOMNI_MAX_GENERATE_CALLS", "10")
    agent = Agent()
    monkeypatch.setattr(main, "create_a1_factory", lambda: lambda: agent)
    monkeypatch.delenv("BIOMNI_EXECUTOR_URL", raising=False)
    client = TestClient(main.create_app())
    client.post("/sessions", json={"session_id": "continue", "workspace_path": str(tmp_path)})
    first = client.post("/sessions/continue/messages/stream", json={"message": "first", "run_id": "first"})
    second = client.post("/sessions/continue/messages/stream", json={"message": "continue", "run_id": "second"})

    assert '"error_code": "agent_iteration_limit"' in first.text
    assert '"ok": false' in first.text.split("event: done", 1)[1]
    assert second.status_code == 200
    assert '"error_code"' not in second.text
    assert "Follow-up completed." in second.text
    assert second.text.count("event: done") == 1
    assert '"ok": true' in second.text.split("event: done", 1)[1]
    assert agent.calls == 2


@pytest.mark.parametrize("exhausted", [False, True])
def test_runtime_policy_closes_underlying_stream_on_truncation_or_caller_close(monkeypatch, exhausted):
    monkeypatch.setenv("BIOMNI_MAX_GENERATE_CALLS", "10")
    closed = []

    class Agent:
        def go_stream_events(self, prompt):
            try:
                self._generate_call_count = 11 if exhausted else 1
                yield {"output": "first step"}
                raise AssertionError("The caller should not resume this stream")
            finally:
                closed.append(True)

    agent = instrument_a1_runtime_policy(Agent())
    stream = agent.go_stream_events("test")
    first = next(stream)
    if exhausted:
        assert first["metadata"]["error_code"] == "agent_iteration_limit"
        assert list(stream) == []
    else:
        assert first == {"output": "first step"}
        stream.close()
    assert closed == [True]


def test_runtime_policy_honors_configurable_generation_limit(monkeypatch):
    monkeypatch.setenv("BIOMNI_MAX_GENERATE_CALLS", "15")

    class Agent:
        def go_stream_events(self, prompt, *, history=None):
            self._generate_call_count = 14
            yield {"output": "<solution>Completed within expanded budget.</solution>"}

    agent = instrument_a1_runtime_policy(Agent())
    steps = list(agent.go_stream_events("request"))

    assert len(steps) == 1
    assert steps[0]["output"] == "<solution>Completed within expanded budget.</solution>"


def test_runtime_policy_default_generation_limit_is_50(monkeypatch):
    monkeypatch.delenv("BIOMNI_MAX_GENERATE_CALLS", raising=False)

    class Agent:
        def go_stream_events(self, prompt, *, history=None):
            self._generate_call_count = 35
            yield {"output": "<solution>Completed complex workflow within default 50-step safety net.</solution>"}

    agent = instrument_a1_runtime_policy(Agent())
    steps = list(agent.go_stream_events("request"))

    assert len(steps) == 1
    assert steps[0]["output"] == "<solution>Completed complex workflow within default 50-step safety net.</solution>"
