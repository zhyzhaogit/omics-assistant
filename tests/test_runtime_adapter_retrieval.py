from biomni.agent.events import AgentEvent
from biomni.agent.retrieval_policy import RetrievalPolicy
from biomni.agent.runtime_adapter import BiomniRuntimeAdapter


class FakeA1WithRetrievers:
    def __init__(self):
        self.tool_calls = []
        self.data_calls = []

    def retrieve_tools(self, query):
        self.tool_calls.append(query)
        return ["tool-a"]

    def retrieve_data_lake(self, query):
        self.data_calls.append(query)
        return ["dataset-a"]

    def go_stream(self, prompt):
        yield {"output": "<solution>done</solution>"}


def test_runtime_adapter_emits_retrieval_events_and_uses_policy_cache():
    fake_a1 = FakeA1WithRetrievers()
    policy = RetrievalPolicy()
    adapter = BiomniRuntimeAdapter(
        a1_factory=lambda: fake_a1,
        session_id="sess-1",
        retrieval_policy=policy,
    )

    first = list(adapter.stream_message("find genes"))
    second = list(adapter.stream_message("find genes"))

    first_retrieval = [event for event in first if event.type == "retrieval_completed"]
    second_retrieval = [event for event in second if event.type == "retrieval_completed"]

    assert [event.metadata["kind"] for event in first_retrieval] == ["tools", "data_lake"]
    assert [event.metadata["cache_hit"] for event in first_retrieval] == [False, False]
    assert [event.metadata["cache_hit"] for event in second_retrieval] == [True, True]
    assert fake_a1.tool_calls == ["find genes"]
    assert fake_a1.data_calls == ["find genes"]


def test_runtime_adapter_skips_missing_retriever_hooks():
    class FakeA1NoRetrievers:
        def go_stream(self, prompt):
            yield {"output": "<solution>done</solution>"}

    adapter = BiomniRuntimeAdapter(
        a1_factory=FakeA1NoRetrievers, session_id="sess-1", retrieval_policy=RetrievalPolicy()
    )

    events = list(adapter.stream_message("hello"))

    assert all(event.type not in {"retrieval_started", "retrieval_completed"} for event in events)
    assert any(isinstance(event, AgentEvent) and event.type == "final_answer" for event in events)
