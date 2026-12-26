import json
import socket
from functools import reduce
from importlib.util import find_spec
from operator import add

import httpx
import pytest
from langchain_core.messages import HumanMessage, SystemMessage

from omics_assistant.llm import get_llm
from omics_assistant.llm_config import build_streaming_capabilities, resolve_llm_config
from omics_assistant.model_profiles import resolve_model_profile


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch):
    def offline(*args, **kwargs):
        pytest.fail("Unexpected network access")

    monkeypatch.setattr(socket, "getaddrinfo", offline)
    monkeypatch.setattr(socket.socket, "connect", offline)
    monkeypatch.setattr(socket.socket, "connect_ex", offline)
    for name in ("BIOMNI_CUSTOM_HEADERS_JSON", "LLM_SOURCE", "GEMINI_API_KEY", "GROQ_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BIOMNI_ENABLE_A1_TOKEN_STREAMING", "true")
    monkeypatch.setenv("BIOMNI_LLM_TIMEOUT_SECONDS", "45")


def test_title_uses_selected_model_and_explicit_deadline():
    client = get_llm("gpt-4o-mini", 0.2, api_key="example", timeout=30.0)
    assert client.model_name == "gpt-4o-mini"
    assert client.request_timeout == 30.0
    assert client.max_retries == 1
    assert client.temperature == 0.2
    assert client.streaming


def test_responses_payload_matches_capabilities():
    settings = resolve_llm_config(model="gpt-5.5", api_key="example")
    client = get_llm(config=settings, stop_sequences=["end"])
    payload = client._get_request_payload("hello", stop=["end"], temperature=0.3)
    assert client.use_responses_api and client.output_version == "v0"
    assert "stop" not in payload and "temperature" not in payload
    caps = build_streaming_capabilities(settings, token_streaming_enabled=True)
    assert caps["responses_api_required"] and not caps["stop_sequences_supported"]


@pytest.mark.parametrize(
    ("provider", "host"), [("Groq", "api.groq.com"), ("Gemini", "generativelanguage.googleapis.com")]
)
def test_compatible_endpoints_require_provider_credentials(provider, host, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "unrelated")
    with pytest.raises(ValueError, match="API_KEY"):
        get_llm("model", source=provider)
    monkeypatch.setenv(f"{provider.upper()}_API_KEY", "specific")
    client = get_llm("model", source=provider)
    assert host in client.openai_api_base
    assert client.openai_api_key.get_secret_value() == "specific"


def test_cloud_adapters_and_local_client():
    azure = get_llm("azure-example", base_url="https://azure.example.test", api_key="example")
    assert azure.deployment_name == "example" and azure.streaming
    anthropic = get_llm("claude-example", api_key="example")
    assert anthropic.max_tokens == 8192 and anthropic.default_request_timeout == 45
    local = get_llm("llama3.1", stop_sequences=["end"])
    assert local.stop == ["end"] and not local.disable_streaming


@pytest.mark.parametrize("raw", ["not a number", "-1", "inf", "nan"])
def test_invalid_deadline_uses_bounded_default(raw, monkeypatch):
    monkeypatch.setenv("BIOMNI_LLM_TIMEOUT_SECONDS", raw)
    assert get_llm("gpt-example", api_key="example").request_timeout == 180


def test_reject_invalid_configuration_before_client_construction(monkeypatch):
    with pytest.raises(ValueError, match="Invalid source"):
        get_llm("model", source="invalid")
    with pytest.raises(ValueError, match="base_url"):
        get_llm("model", source="Custom")
    monkeypatch.setenv("BIOMNI_CUSTOM_HEADERS_JSON", "{")
    with pytest.raises(ValueError, match="valid JSON"):
        get_llm("model", source="Custom", base_url="https://example.test")


def lookup(value: int) -> str:
    """Look up a test value."""
    return str(value)


@pytest.fixture
def exchange(monkeypatch):
    requests = []
    responses = []

    def send(self, request, **kwargs):
        requests.append(request)
        response = responses.pop(0)
        if not isinstance(request, httpx.Request):
            return httpx2.Response(
                response.status_code, headers=dict(response.headers), content=response.content, request=request
            )
        response.request = request
        return response

    monkeypatch.setattr(httpx.Client, "send", send)
    if find_spec("httpx2"):
        import httpx2

        monkeypatch.setattr(httpx2.Client, "send", send)
    return requests, responses


def chat_stream(deltas, finish):
    events = []
    for delta in [*deltas, {}]:
        choice = {"index": 0, "delta": delta, "finish_reason": None if delta else finish}
        events.append("data: " + json.dumps({"id": "chatcmpl-test", "choices": [choice]}))
    return httpx.Response(
        200, headers={"Content-Type": "text/event-stream"}, text="\n\n".join([*events, "data: [DONE]", ""])
    )


@pytest.mark.parametrize(
    ("provider", "endpoint", "host"),
    [
        ("OpenAI", None, "api.openai.com"),
        ("AzureOpenAI", "https://azure.example.test", "azure.example.test"),
        ("Groq", None, "api.groq.com"),
        ("Gemini", None, "generativelanguage.googleapis.com"),
        ("Custom", "https://gateway.example.test/v1", "gateway.example.test"),
    ],
)
def test_stream_assembles_split_tool_arguments(provider, endpoint, host, exchange):
    requests, responses = exchange
    first = {"index": 0, "id": "call_1", "type": "function", "function": {"name": "lookup", "arguments": '{"value":'}}
    last = {"index": 0, "function": {"arguments": "42}"}}
    deltas = [{"role": "assistant", "tool_calls": [first]}, {"tool_calls": [last]}]
    if provider == "Custom":
        deltas.insert(0, {"reasoning_content": "test reasoning"})
    responses.append(chat_stream(deltas, "tool_calls"))
    client = get_llm("example", source=provider, base_url=endpoint, api_key="test")
    message = reduce(add, client.bind_tools([lookup]).stream("lookup 42"))
    assert requests[0].url.host == host
    assert json.loads(requests[0].content)["tools"][0]["function"]["name"] == "lookup"
    assert message.tool_calls == [{"name": "lookup", "args": {"value": 42}, "id": "call_1", "type": "tool_call"}]
    if provider == "Custom":
        assert message.additional_kwargs["reasoning_content"] == "test reasoning"


@pytest.mark.parametrize("provider", ["Custom", "OpenAI", "Gemini", "Groq"])
def test_title_invoke_uses_explicit_gateway(provider, exchange):
    requests, responses = exchange
    responses.append(chat_stream([{"role": "assistant", "content": "测试"}, {"content": "标题"}], "stop"))
    client = get_llm(
        "example", 0.2, source=provider, base_url="https://gateway.example.test/v1", api_key="test", timeout=30
    )
    result = client.invoke([SystemMessage(content="Generate a title"), HumanMessage(content="example")])
    assert result.content == "测试标题"
    assert str(requests[0].url) == "https://gateway.example.test/v1/chat/completions"
    assert requests[0].extensions["timeout"]["read"] == 30


@pytest.mark.parametrize("provider", ["OpenAI", "Anthropic", "Gemini", "Groq", "AzureOpenAI", "Ollama"])
def test_private_endpoint_never_inherits_public_credentials(provider, monkeypatch):
    variable = "AZURE_OPENAI_API_KEY" if provider == "AzureOpenAI" else f"{provider.upper()}_API_KEY"
    monkeypatch.setenv(variable, "public-token")
    with pytest.raises(ValueError, match="api_key"):
        get_llm("example", source=provider, base_url="https://private.example.test")


@pytest.mark.parametrize("provider", ["Custom", "OpenAI", "Groq", "Gemini"])
def test_profile_gateway_isolates_global_credentials(provider, exchange, monkeypatch):
    monkeypatch.setenv("BIOMNI_CUSTOM_BASE_URL", "https://primary.example.test")
    monkeypatch.setenv("BIOMNI_CUSTOM_API_KEY", "primary-token")
    monkeypatch.setenv("BIOMNI_CUSTOM_HEADERS_JSON", '{"X-Private": "primary-secret"}')
    monkeypatch.setenv("OPENAI_API_KEY", "unrelated")
    entry = {"id": "other", "model": "example", "source": provider, "base_url": "https://other.example.test/v1"}
    if provider != "Custom":
        entry["api_key"] = "other-token"
    monkeypatch.setenv("BIOMNI_MODEL_PROFILES_JSON", json.dumps([entry]))
    requests, responses = exchange
    responses.append(chat_stream([{"role": "assistant", "content": "ok"}], "stop"))
    client = get_llm(config=resolve_model_profile("other"))
    assert client.invoke("hello").content == "ok"
    assert requests[0].url.host == "other.example.test"
    assert requests[0].headers["authorization"] == "Bearer " + entry.get("api_key", "EMPTY")
    assert "X-Private" not in requests[0].headers


def test_orphan_custom_key_cannot_reach_public_endpoint(monkeypatch):
    monkeypatch.setenv("BIOMNI_CUSTOM_API_KEY", "private-token")
    with pytest.raises(ValueError, match="BIOMNI_CUSTOM_BASE_URL"):
        get_llm("gpt-4o", source="OpenAI", api_key="private-token")


def test_azure_uses_its_own_credentials(monkeypatch, exchange):
    monkeypatch.setenv("OPENAI_API_KEY", "unrelated")
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "azure-token")
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://azure.example.test")
    requests, responses = exchange
    responses.append(chat_stream([{"role": "assistant", "content": "ok"}], "stop"))
    assert get_llm("azure-example").invoke("hello").content == "ok"
    assert requests[0].url.host == "azure.example.test"
    assert requests[0].headers["api-key"] == "azure-token"


@pytest.mark.parametrize(
    ("provider", "path", "response"),
    [
        (
            "Anthropic",
            "/v1/messages",
            {
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": "claude-example",
                "content": [{"type": "tool_use", "id": "call_1", "name": "lookup", "input": {"value": 42}}],
                "stop_reason": "tool_use",
                "usage": {"input_tokens": 2, "output_tokens": 3},
            },
        ),
        (
            "Ollama",
            "/api/chat",
            {
                "model": "llama3.1",
                "done": True,
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{"function": {"name": "lookup", "arguments": {"value": 42}}}],
                },
            },
        ),
    ],
)
def test_native_tool_invocation(provider, path, response, exchange, monkeypatch):
    monkeypatch.setenv("BIOMNI_ENABLE_A1_TOKEN_STREAMING", "false")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "unrelated")
    monkeypatch.setenv("OLLAMA_API_KEY", "unrelated")
    requests, responses = exchange
    responses.append(httpx.Response(200, json=response))
    client = get_llm(response["model"], source=provider, base_url="https://gateway.example.test", api_key="test")
    result = client.bind_tools([lookup]).invoke("lookup 42")
    assert result.tool_calls[0]["name"] == "lookup"
    assert result.tool_calls[0]["args"] == {"value": 42}
    assert json.loads(requests[0].content)["tools"]
    assert str(requests[0].url) == "https://gateway.example.test" + path
    if provider == "Anthropic":
        assert requests[0].headers["x-api-key"] == "test"
        assert "authorization" not in requests[0].headers
    else:
        assert requests[0].headers["authorization"] == "Bearer test"


@pytest.mark.parametrize("model", ["amazon.nova-lite-v1:0", "meta.llama3-1-70b-instruct-v1:0"])
def test_bedrock_streams_bound_tools(model, monkeypatch):
    from botocore.client import BaseClient

    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")
    monkeypatch.setenv("AWS_CONFIG_FILE", "/dev/null")
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", "/dev/null")
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")

    def capture(self, operation_name, api_params):
        if "body" in api_params:
            assert "tools" in json.loads(api_params["body"]), "Bedrock request omitted bound tools"
        assert operation_name == "ConverseStream"
        assert api_params["toolConfig"]["tools"][0]["toolSpec"]["name"] == "lookup"
        start = {"toolUse": {"toolUseId": "call_1", "name": "lookup"}}
        delta = {"toolUse": {"input": '{"value":42}'}}
        return {
            "stream": [
                {"messageStart": {"role": "assistant"}},
                {"contentBlockStart": {"contentBlockIndex": 0, "start": start}},
                {"contentBlockDelta": {"contentBlockIndex": 0, "delta": delta}},
                {"contentBlockStop": {"contentBlockIndex": 0}},
                {"messageStop": {"stopReason": "tool_use"}},
            ]
        }

    monkeypatch.setattr(BaseClient, "_make_api_call", capture)
    client = get_llm(model)
    assert client.config.read_timeout == 45
    result = reduce(add, client.bind_tools([lookup]).stream("lookup 42"))
    assert result.tool_calls[0]["args"] == {"value": 42}
