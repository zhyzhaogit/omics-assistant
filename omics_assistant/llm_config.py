"""Omics Assistant provider settings, adapted from biomni/llm_config.py.

The workbench extracted provider settings from Biomni's model logic.
Modified for independent use. Upstream Biomni Team, Apache-2.0. See NOTICE.
"""

import json
import os
from dataclasses import dataclass, field
from typing import Literal, cast, get_args

SourceType = Literal["OpenAI", "AzureOpenAI", "Anthropic", "Gemini", "Groq", "Ollama", "Bedrock", "Custom"]
ALLOWED_SOURCES = frozenset(get_args(SourceType))


@dataclass(frozen=True, slots=True)
class LLMConfig:
    model: str
    temperature: float
    source: SourceType
    base_url: str | None = field(default=None, repr=False)
    api_key: str = field(default="EMPTY", repr=False)

    @property
    def requires_responses(self) -> bool:
        return self.source == "OpenAI" and self.model.lower().startswith("gpt-5")

    @property
    def supports_stop(self) -> bool:
        name = self.model.lower().removeprefix("azure-")
        return not name.startswith(("gpt-5", "gpt-6", "o1", "o3", "o4")) and not any(
            marker in name for marker in ("reasoner", "thinking", "deepseek-r1", "qwq")
        )


def detect_llm_source(model: str, *, base_url: str | None = None) -> SourceType:
    override = os.getenv("LLM_SOURCE", "").strip()
    if override in ALLOWED_SOURCES:
        return cast("SourceType", override)
    name = model.lower()
    if name.startswith(("anthropic.", "amazon.", "meta.", "mistral.", "cohere.", "ai21.", "us.", "eu.", "apac.")):
        return "Bedrock"
    if name.startswith("azure-"):
        return "AzureOpenAI"
    if name.startswith("claude-"):
        return "Anthropic"
    if name.startswith("gemini-"):
        return "Gemini"
    if name.startswith("gpt-oss"):
        return "Ollama"
    if name.startswith(("gpt-", "o1", "o3", "o4")):
        return "OpenAI"
    if "groq" in name:
        return "Groq"
    if base_url:
        return "Custom"
    if "/" in name or name.startswith(
        ("llama", "mistral", "qwen", "gemma", "phi", "deepseek", "dolphin", "orca", "vicuna")
    ):
        return "Ollama"
    raise ValueError("Unable to determine model source. Please specify 'source' parameter.")


def resolve_llm_config(
    *,
    model: str | None = None,
    temperature: float | None = None,
    source: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    config: object | None = None,
) -> LLMConfig:
    """Use explicit call arguments first, then settings supplied by the runtime."""
    model = (
        model
        or getattr(config, "model", None)
        or getattr(config, "llm_model", None)
        or getattr(config, "llm", None)
        or "gpt-4o"
    ).strip()
    if temperature is None:
        temperature = getattr(config, "temperature", None)
    configured_source = getattr(config, "source", None)
    configured_url = getattr(config, "base_url", None)
    # Credentials belong to the configured provider and endpoint as a pair.
    if not source or source == configured_source:
        if base_url is None:
            base_url = configured_url
        if api_key is None and base_url == configured_url:
            api_key = getattr(config, "api_key", None)
    provider = source or configured_source or detect_llm_source(model, base_url=base_url)
    if provider not in ALLOWED_SOURCES:
        raise ValueError(f"Invalid source: {provider}")
    return LLMConfig(
        model, 0.7 if temperature is None else temperature, cast("SourceType", provider), base_url, api_key or "EMPTY"
    )


def build_custom_headers() -> dict[str, str] | None:
    headers = {}
    agent = os.getenv("BIOMNI_CUSTOM_USER_AGENT") or os.getenv("OPENAI_USER_AGENT")
    if agent:
        headers.update({"User-Agent": agent, "Accept": "application/json"})
    raw = os.getenv("BIOMNI_CUSTOM_HEADERS_JSON")
    if raw:
        try:
            extra = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError("BIOMNI_CUSTOM_HEADERS_JSON must be valid JSON") from exc
        if not isinstance(extra, dict) or not all(isinstance(value, str) for value in extra.values()):
            raise ValueError("BIOMNI_CUSTOM_HEADERS_JSON must be a JSON object with string keys and values")
        headers.update(extra)
    return headers or None


def model_family(model: str) -> str:
    name = model.lower().removeprefix("anthropic.")
    for family in ("gpt-5", "gpt", "claude", "gemini", "llama", "qwen", "mistral"):
        if name.startswith(family) or (family in ("llama", "qwen", "mistral") and family in name):
            return family
    return name.partition(":")[0].partition("/")[0] or "unknown"


def build_streaming_capabilities(config: LLMConfig, *, token_streaming_enabled: bool) -> dict[str, object]:
    return {
        "events": True,
        "token_delta": token_streaming_enabled,
        "mode": "token_delta" if token_streaming_enabled else "graph_step",
        "provider": config.source,
        "model_family": model_family(config.model),
        "responses_api_required": config.requires_responses,
        "stop_sequences_supported": config.supports_stop,
    }
