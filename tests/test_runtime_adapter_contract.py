import pytest
from biomni.agent.runtime_adapter import BiomniRuntimeAdapter, extract_legacy_solution, is_internal_retry_text


class FakeA1RecordsPrompt:
    def __init__(self):
        self.prompts = []

    def go_stream(self, prompt):
        self.prompts.append(prompt)
        yield {"output": "<solution>ok</solution>"}


def test_adapter_reuses_same_a1_instance_for_session():
    fake = FakeA1RecordsPrompt()
    calls = []

    def factory():
        calls.append(True)
        return fake

    adapter = BiomniRuntimeAdapter(a1_factory=factory, session_id="sess-1")

    list(adapter.stream_message("first"))
    list(adapter.stream_message("second"))

    assert len(calls) == 1
    assert fake.prompts == ["first", "second"]


def test_cancelled_run_does_not_request_another_agent_step():
    class TwoStepA1:
        def __init__(self):
            self.second_step_requested = False

        def go_stream(self, prompt):
            yield {"output": "<execute>print(1)</execute>"}
            self.second_step_requested = True
            yield {"output": "<solution>must not run</solution>"}

    class ConfirmingExecutor:
        def cancel_run(self, run_id):
            return {"accepted": True, "terminated": True, "namespace_reset": True}

    a1 = TwoStepA1()
    adapter = BiomniRuntimeAdapter(
        a1_factory=lambda: a1,
        session_id="sess-1",
        executor_client=ConfirmingExecutor(),
    )
    adapter.bind_run("run-1")
    events = adapter.stream_message("run")
    while next(events).type != "tool_call_started":
        pass
    assert adapter.cancel_run("run-1") == {
        "accepted": True,
        "terminated": True,
        "namespace_reset": True,
    }
    remaining = list(events)
    assert a1.second_step_requested is False
    assert [event.type for event in remaining] == ["error", "done"]
    assert remaining[0].metadata["error_code"] == "run_cancelled"


def test_adapter_accepts_file_metadata_in_stream_message_trace():
    adapter = BiomniRuntimeAdapter(a1_factory=FakeA1RecordsPrompt, session_id="sess-1")

    events = list(adapter.stream_message("analyze", files=["workspace/input.csv"]))

    assert events[0].type == "trace"
    assert events[0].metadata["phase"] == "runtime_started"
    file_trace = next(event for event in events if event.metadata.get("files"))
    assert file_trace.metadata["files"] == ["workspace/input.csv"]
    assert events[-2].type == "final_answer"


def test_attached_files_are_injected_into_the_a1_prompt():
    fake = FakeA1RecordsPrompt()
    adapter = BiomniRuntimeAdapter(a1_factory=lambda: fake, session_id="sess-1")

    list(adapter.stream_message("analyze", files=["workspace/input.csv"]))

    assert "workspace/input.csv" in fake.prompts[0]
    assert "analyze" in fake.prompts[0]
    assert "<execute>" in fake.prompts[0]


def test_prompt_without_files_is_forwarded_unchanged():
    fake = FakeA1RecordsPrompt()
    adapter = BiomniRuntimeAdapter(a1_factory=lambda: fake, session_id="sess-1")

    list(adapter.stream_message("analyze"))

    assert fake.prompts == ["analyze"]


def test_task_context_is_labeled_as_unconfirmed_hint_in_current_prompt_only():
    fake = FakeA1RecordsPrompt()
    adapter = BiomniRuntimeAdapter(a1_factory=lambda: fake, session_id="sess-1")
    context = {
        "inputs": [{"name": "matrix.csv", "sha256": "abc"}],
        "modality_hint": "bulk_rna_seq",
        "comparison_hint": "treated_vs_control",
    }
    list(adapter.stream_message("analyze", task_context=context))
    list(adapter.stream_message("follow-up"))
    assert '"sha256": "abc"' in fake.prompts[0]
    assert "不是已确认的实验设计" in fake.prompts[0]
    assert "不要套用 RNA" in fake.prompts[0]
    assert "已记录任务上下文" not in fake.prompts[1]


def test_adapter_rejects_empty_prompt():
    adapter = BiomniRuntimeAdapter(a1_factory=FakeA1RecordsPrompt, session_id="sess-1")

    with pytest.raises(ValueError):
        list(adapter.stream_message(""))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("<solution>Done</solution>", "Done"),
        ("before <solution>  4  </solution> after", "4"),
        ("no solution", None),
        ("<solution></solution>", None),
    ],
)
def test_extract_legacy_solution(text, expected):
    assert extract_legacy_solution(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "Each response must include either <execute> or <solution>.",
        "Please retry with the required format.",
        "标签解析失败，请重试。",
    ],
)
def test_is_internal_retry_text_detects_known_retry_markers(text):
    assert is_internal_retry_text(text)


def test_is_internal_retry_text_allows_normal_answer():
    assert not is_internal_retry_text("BRCA1 helps repair DNA damage.")


def test_delegated_executions_surface_without_reexecution():
    class FakeA1Delegates:
        def __init__(self):
            self.calls = []

        def _delegating_runner(self, language, profile_id):
            return lambda code: ""

        def go_stream(self, prompt):
            yield {"output": "<execute>print(1)</execute>"}
            self._pending_executor_events = [
                {"type": "execution_started", "content": "print(1)", "metadata": {"language": "python"}},
                {"type": "execution_stdout", "content": "1\n", "metadata": {"stream": "stdout"}},
                {"type": "execution_completed", "metadata": {"exit_code": 0, "ok": True}},
            ]
            yield {"output": "<observation>1\n</observation>"}

    class FakeExecutorClient:
        def __init__(self):
            self.stream_calls = 0

        def stream_execute(self, **kwargs):
            self.stream_calls += 1
            yield {"type": "execution_completed", "metadata": {"exit_code": 0, "ok": True}}

    a1 = FakeA1Delegates()
    executor = FakeExecutorClient()
    adapter = BiomniRuntimeAdapter(
        a1_factory=lambda: a1,
        session_id="sess-1",
        executor_client=executor,
    )

    events = list(adapter.stream_message("run", files=["input.csv"]))

    assert executor.stream_calls == 0, "delegated rounds must not re-execute"
    types = [event.type for event in events]
    assert "execution_started" in types
    assert "execution_stdout" in types
    assert "execution_completed" in types
    assert a1._pending_executor_events is None


def test_workspace_inventory_injected_when_no_files_attached(tmp_path):
    (tmp_path / "inputs").mkdir()
    (tmp_path / "inputs" / "series.csv").write_text("x,y\n1,2\n")
    (tmp_path / "notes.txt").write_text("hi")

    class FakeA1RecordsPrompt:
        def __init__(self):
            self.prompts = []

        def go_stream(self, prompt):
            self.prompts.append(prompt)
            yield {"output": "<solution>ok</solution>"}

    fake = FakeA1RecordsPrompt()
    adapter = BiomniRuntimeAdapter(
        a1_factory=lambda: fake,
        session_id="sess-1",
        workspace_path=str(tmp_path),
    )

    list(adapter.stream_message("analyze the series data"))

    assert "inputs/series.csv" in fake.prompts[0]
    assert "notes.txt" in fake.prompts[0]
    assert "analyze the series data" in fake.prompts[0]


def test_workspace_inventory_absent_without_workspace():
    class FakeA1RecordsPrompt:
        def go_stream(self, prompt):
            yield {"output": "<solution>ok</solution>"}

    adapter = BiomniRuntimeAdapter(a1_factory=FakeA1RecordsPrompt, session_id="sess-1")
    events = list(adapter.stream_message("hello"))
    assert events[-2].type == "final_answer"


@pytest.mark.parametrize("branch", ["empty", "attached", "inventory"])
@pytest.mark.parametrize("modality", [None, "metabolomics", "bulk_rna_seq"])
def test_execution_advice_is_rna_specific_only_for_current_confirmed_design(tmp_path, branch, modality):
    files = ["uploads/abundance.csv"] if branch == "attached" else []
    if branch == "inventory":
        (tmp_path / "abundance.csv").write_text("feature,s1\nf1,1\n")
    fake = FakeA1RecordsPrompt()
    adapter = BiomniRuntimeAdapter(a1_factory=lambda: fake, session_id="sess-1")
    if branch == "inventory":
        adapter.workspace_path = str(tmp_path)
    context = {"modality_hint": "bulk_rna_seq", "confirmed_design": None}
    if modality is not None:
        context["confirmed_design"] = {"modality": modality, "contrast": ["WT", "KO"]}
    list(adapter.stream_message("请用 Python 计算并保存结果", files=files, task_context=context))
    prompt = fake.prompts[0]
    assert ("PyDESeq2" in prompt) == (modality == "bulk_rna_seq")
    if modality == "bulk_rna_seq":
        assert "samples" in prompt and "genes" in prompt
        assert "If you choose" in prompt
    assert "de_results" not in prompt
    assert "script" in prompt or "脚本" in prompt
    assert "<execute>" in prompt or "代码块" in prompt
    assert len(fake.prompts) == 1


def test_generic_explicit_execution_preserves_recovery_without_rna_anchoring():
    from biomni.agent.runtime_adapter import reinforce_explicit_execution_request

    prompt = reinforce_explicit_execution_request("用 Python 计算 2, 4, 6, 8 的均值")
    assert "PyDESeq2" not in prompt
    assert "Traceback" in prompt
    assert "可复现" in prompt
    assert "最终成功版本" in prompt


def test_tooluniverse_prompt_note_requires_administrator_enablement(monkeypatch):
    from biomni.agent.runtime_adapter import reinforce_explicit_execution_request

    monkeypatch.delenv("BIOMNI_TOOLUNIVERSE_ENABLED", raising=False)
    disabled = reinforce_explicit_execution_request("用 Python 查询 P05067")
    assert "ToolUniverse" not in disabled
    assert "query_uniprot_function" not in disabled

    monkeypatch.setenv("BIOMNI_TOOLUNIVERSE_ENABLED", "true")
    enabled = reinforce_explicit_execution_request("用 Python 查询 P05067")
    assert "query_uniprot_function" in enabled
    assert "protocol_ok" in enabled
    assert "不接受文件、矩阵、URL 或任意工具名" in enabled


def test_mcp_registry_prompt_note_reflects_configured_servers(monkeypatch):
    from biomni.agent.runtime_adapter import reinforce_explicit_execution_request

    monkeypatch.delenv("BIOMNI_MCP_SERVERS", raising=False)
    monkeypatch.delenv("BIOMNI_MCP_CONFIG_PATH", raising=False)
    plain = reinforce_explicit_execution_request("用 Python 分析 counts.csv")
    assert "已注册 MCP 工具服务" not in plain

    monkeypatch.setenv(
        "BIOMNI_MCP_SERVERS",
        '[{"name": "pubmed", "command": ["python3", "pubmed.py"], "allowed_tools": ["search_papers"]}]',
    )
    with_mcp = reinforce_explicit_execution_request("用 Python 分析 counts.csv")
    assert "已注册 MCP 工具服务" in with_mcp
    assert "pubmed" in with_mcp
    assert "search_papers" in with_mcp


def test_a1_accumulates_usage_and_runtime_adapter_forwards_to_done():
    from types import SimpleNamespace

    from biomni.agent.a1 import A1

    agent = A1.__new__(A1)
    agent._reset_run_usage()
    agent._accumulate_run_usage(
        SimpleNamespace(usage_metadata={"input_tokens": 100, "output_tokens": 25, "total_tokens": 125})
    )
    agent._accumulate_run_usage(
        SimpleNamespace(response_metadata={"token_usage": {"prompt_tokens": 80, "completion_tokens": 20}})
    )
    assert agent._last_run_usage == {
        "generate_calls": 2,
        "input_tokens": 180,
        "output_tokens": 45,
        "total_tokens": 225,
        "last_input_tokens": 80,
    }

    fake = FakeA1RecordsPrompt()
    fake._last_run_usage = dict(agent._last_run_usage)
    adapter = BiomniRuntimeAdapter(a1_factory=lambda: fake, session_id="sess-usage")
    events = list(adapter.stream_message("仅讨论分析方法，不运行代码。"))
    assert events[-1].type == "done"
    assert events[-1].metadata["usage"]["total_tokens"] == 225
    assert events[-1].metadata["usage"]["last_input_tokens"] == 80


@pytest.mark.parametrize("branch", ["attached", "inventory", "explicit_code_discussion"])
def test_fusion_does_not_force_execution_from_files_or_natural_language_hints(tmp_path, branch):
    (tmp_path / "results").mkdir()
    output = tmp_path / "results" / "existing.csv"
    output.write_text("metric,value\nmean,5\n")
    before = output.stat().st_mtime_ns
    fake = FakeA1RecordsPrompt()
    fake.require_execution = True  # A reused instance must not retain a prior mandate.
    adapter = BiomniRuntimeAdapter(a1_factory=lambda: fake, session_id="sess-discussion")
    files = ["results/existing.csv"] if branch == "attached" else []
    if branch != "explicit_code_discussion":
        adapter.workspace_path = str(tmp_path)
    message = "仅讨论已有结果，不执行新的分析。"
    if branch == "explicit_code_discussion":
        message = "请解释如何用 Python 计算均值，但不要执行代码。"
    events = list(adapter.stream_message(message, files=files))
    assert fake.require_execution is False
    assert message in fake.prompts[0]
    assert "MUST start by emitting" not in fake.prompts[0]
    assert not any(event.type.startswith("execution_") or event.type == "artifact_created" for event in events)
    assert output.stat().st_mtime_ns == before
    if branch in {"attached", "inventory"}:
        assert "current request" in fake.prompts[0]
        assert "discussion" in fake.prompts[0]


def test_soft_execution_hint_does_not_override_a_no_execution_request():
    from biomni.agent.runtime_adapter import reinforce_explicit_execution_request

    prompt = reinforce_explicit_execution_request("Do not run Python; only explain the method.")
    assert "本次用户要求计算" in prompt
    assert "只讨论" in prompt
    assert "Traceback" in prompt
