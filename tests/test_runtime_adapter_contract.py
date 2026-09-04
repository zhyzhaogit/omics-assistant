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
