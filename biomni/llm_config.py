from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from biomni.config import BiomniConfig

SourceType = Literal["OpenAI", "AzureOpenAI", "Anthropic", "Ollama", "Gemini", "Bedrock", "Groq", "Custom"]
ALLOWED_SOURCES: set[str] = set(SourceType.__args__)


@dataclass(frozen=True)
class LLMConfig:
    """Resolved LLM construction settings for Biomni providers.

    This is intentionally provider-agnostic and contains only normalized values.
    Provider SDK objects are still built by ``biomni.llm.get_llm`` for backwards
    compatibility with existing A1 callers.
    """

    model: str
    temperature: float
    source: SourceType
    base_url: str | None = None
    api_key: str = "EMPTY"


def _config_value(config: BiomniConfig, *names: str):
    for name in names:
        if hasattr(config, name):
            value = getattr(config, name)
            if value is not None:
                return value
    return None


def detect_llm_source(model: str, *, base_url: str | None = None) -> SourceType:
    """Detect the Biomni LLM provider from explicit environment or model shape."""

    env_source = os.getenv("LLM_SOURCE")
    if env_source in ALLOWED_SOURCES:
        return env_source  # type: ignore[return-value]

    if model[:7] == "claude-":
        return "Anthropic"
    if model[:7] == "gpt-oss":
        return "Ollama"
    if model[:4] == "gpt-":
        return "OpenAI"
    if model.startswith("azure-"):
        return "AzureOpenAI"
    if model[:7] == "gemini-":
        return "Gemini"
    if "groq" in model.lower():
        return "Groq"
    if base_url is not None:
        return "Custom"
    if "/" in model or any(
        name in model.lower()
        for name in [
            "llama",
            "mistral",
            "qwen",
            "gemma",
            "phi",
            "dolphin",
            "orca",
            "vicuna",
            "deepseek",
        ]
    ):
        return "Ollama"
    if model.startswith(("anthropic.claude-", "amazon.titan-", "meta.llama-", "mistral.", "cohere.", "ai21.", "us.")):
        return "Bedrock"
    raise ValueError("Unable to determine model source. Please specify 'source' parameter.")


def resolve_llm_config(
    *,
    model: str | None = None,
    temperature: float | None = None,
    source: SourceType | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    config: BiomniConfig | None = None,
) -> LLMConfig:
    """Resolve LLM settings while preserving legacy ``get_llm`` precedence."""

    if config is not None:
        if model is None:
            model = _config_value(config, "llm_model", "llm")
        if temperature is None:
            temperature = _config_value(config, "temperature")
        if source is None:
            source = _config_value(config, "source")
        if base_url is None:
            base_url = _config_value(config, "base_url")
        if api_key is None:
            api_key = _config_value(config, "api_key") or "EMPTY"

    resolved_model = model or "claude-3-5-sonnet-20241022"
    resolved_temperature = 0.7 if temperature is None else temperature
    resolved_api_key = api_key or "EMPTY"
    resolved_source = source or detect_llm_source(resolved_model, base_url=base_url)

    return LLMConfig(
        model=resolved_model,
        temperature=resolved_temperature,
        source=resolved_source,
        base_url=base_url,
        api_key=resolved_api_key,
    )


def build_custom_headers() -> dict[str, str] | None:
    """Build OpenAI-compatible custom endpoint headers from Biomni env vars."""

    default_headers: dict[str, str] = {}
    custom_user_agent = os.getenv("BIOMNI_CUSTOM_USER_AGENT") or os.getenv("OPENAI_USER_AGENT")
    if custom_user_agent:
        default_headers["User-Agent"] = custom_user_agent
        default_headers["Accept"] = "application/json"

    custom_headers_json = os.getenv("BIOMNI_CUSTOM_HEADERS_JSON")
    if custom_headers_json:
        try:
            custom_headers = json.loads(custom_headers_json)
        except json.JSONDecodeError as e:
            raise ValueError("BIOMNI_CUSTOM_HEADERS_JSON must be valid JSON") from e
        if not isinstance(custom_headers, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in custom_headers.items()
        ):
            raise ValueError("BIOMNI_CUSTOM_HEADERS_JSON must be a JSON object with string keys and values")
        default_headers.update(custom_headers)

    return default_headers or None


def model_family(model: str) -> str:
    normalized = model.lower()
    if normalized.startswith("gpt-5"):
        return "gpt-5"
    if normalized.startswith("gpt-"):
        return "gpt"
    if normalized.startswith("claude-") or normalized.startswith("anthropic.claude-"):
        return "claude"
    if normalized.startswith("gemini-"):
        return "gemini"
    if "llama" in normalized:
        return "llama"
    if "qwen" in normalized:
        return "qwen"
    if "mistral" in normalized:
        return "mistral"
    return normalized.split(":", 1)[0].split("/", 1)[0] or "unknown"


def build_streaming_capabilities(config: LLMConfig, *, token_streaming_enabled: bool) -> dict[str, object]:
    family = model_family(config.model)
    responses_api_required = config.source == "OpenAI" and family == "gpt-5"
    return {
        "events": True,
        "token_delta": bool(token_streaming_enabled),
        "mode": "token_delta" if token_streaming_enabled else "graph_step",
        "provider": config.source,
        "model_family": family,
        "responses_api_required": responses_api_required,
        "stop_sequences_supported": not responses_api_required,
    }
