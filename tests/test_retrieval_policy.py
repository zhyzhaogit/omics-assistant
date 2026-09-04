import pytest

from biomni.agent.retrieval_policy import RetrievalCache, RetrievalPolicy, RetrievalPolicyConfig


def test_retrieval_policy_cache_hit_reuses_result_without_calling_loader():
    calls = []
    cache = RetrievalCache(max_entries=10)
    policy = RetrievalPolicy(cache=cache)

    def loader():
        calls.append("load")
        return ["tool-a", "tool-b"]

    first = policy.get_or_load("tools", query="find genes", loader=loader)
    second = policy.get_or_load("tools", query="find genes", loader=loader)

    assert first.items == ["tool-a", "tool-b"]
    assert second.items == ["tool-a", "tool-b"]
    assert first.cache_hit is False
    assert second.cache_hit is True
    assert calls == ["load"]


def test_retrieval_policy_cache_key_includes_kind_query_and_context_fingerprint():
    cache = RetrievalCache(max_entries=10)
    policy = RetrievalPolicy(cache=cache)

    first = policy.get_or_load("tools", query="q", context={"files": ["a.csv"]}, loader=lambda: ["a"])
    second = policy.get_or_load("tools", query="q", context={"files": ["b.csv"]}, loader=lambda: ["b"])

    assert first.items == ["a"]
    assert second.items == ["b"]
    assert second.cache_hit is False


def test_retrieval_policy_lru_evicts_oldest_entry():
    cache = RetrievalCache(max_entries=2)
    policy = RetrievalPolicy(cache=cache)

    policy.get_or_load("tools", query="one", loader=lambda: ["one"])
    policy.get_or_load("tools", query="two", loader=lambda: ["two"])
    policy.get_or_load("tools", query="one", loader=lambda: ["one-again"])
    result = policy.get_or_load("tools", query="three", loader=lambda: ["three"])

    assert result.items == ["three"]
    assert policy.get_or_load("tools", query="two", loader=lambda: ["two-again"]).items == ["two-again"]


def test_retrieval_policy_can_disable_cache():
    calls = []
    policy = RetrievalPolicy(config=RetrievalPolicyConfig(enabled=False))

    def loader():
        calls.append("load")
        return calls.copy()

    first = policy.get_or_load("tools", query="q", loader=loader)
    second = policy.get_or_load("tools", query="q", loader=loader)

    assert first.cache_hit is False
    assert second.cache_hit is False
    assert calls == ["load", "load"]


def test_retrieval_policy_rejects_empty_kind_or_query():
    policy = RetrievalPolicy()

    with pytest.raises(ValueError, match="kind is required"):
        policy.get_or_load("", query="q", loader=lambda: [])

    with pytest.raises(ValueError, match="query is required"):
        policy.get_or_load("tools", query="", loader=lambda: [])
