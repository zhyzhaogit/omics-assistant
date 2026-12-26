"""Build Omics Assistant chat models using the installed LangChain adapters.

Adapted from Biomni provider logic (Biomni Team, Apache-2.0) and the
workbench's reasoning metadata handling. Omics Assistant v3 isolates
provider configuration and tool binding. See LICENSE and NOTICE.
"""

import math
import os
from typing import TYPE_CHECKING, Any

from langchain_openai import ChatOpenAI

from .llm_config import build_custom_headers, resolve_llm_config

if TYPE_CHECKING:
    from langchain_core.language_models import BaseChatModel

    from .llm_config import SourceType


def _timeout(seconds: float | None) -> float:
    if seconds is not None and math.isfinite(seconds) and seconds > 0:
        return seconds
    try:
        configured = float(os.getenv("BIOMNI_LLM_TIMEOUT_SECONDS", "180"))
    except ValueError:
        return 180.0
    return configured if math.isfinite(configured) and configured > 0 else 180.0


def _preserve_reasoning(message, raw) -> None:
    if isinstance(raw, dict):
        text = raw.get("reasoning_content") or raw.get("reasoning")
        if isinstance(text, str) and text:
            message.additional_kwargs["reasoning_content"] = text


class _CustomChat(ChatOpenAI):
    """Retain extensions omitted by the standard OpenAI message converter."""

    def _convert_chunk_to_generation_chunk(self, chunk, default_chunk_class, base_generation_info):
        result = super()._convert_chunk_to_generation_chunk(chunk, default_chunk_class, base_generation_info)
        choices = chunk.get("choices") or chunk.get("chunk", {}).get("choices")
        if result is not None and choices:
            _preserve_reasoning(result.message, choices[0].get("delta"))
        return result

    def _create_chat_result(self, response, generation_info=None):
        result = super()._create_chat_result(response, generation_info)
        data = response if isinstance(response, dict) else response.model_dump(warnings=False)
        for choice, generation in zip(data["choices"], result.generations, strict=False):
            _preserve_reasoning(generation.message, choice.get("message"))
        return result


class _ResponsesChat(ChatOpenAI):
    def _get_request_payload(self, input_, *, stop=None, **kwargs):
        payload = super()._get_request_payload(input_, **kwargs)
        for unsupported in ("stop", "temperature"):
            payload.pop(unsupported, None)
        return payload


def get_llm(
    model: str | None = None,
    temperature: float | None = None,
    stop_sequences: list[str] | None = None,
    source: "SourceType | None" = None,
    base_url: str | None = None,
    api_key: str | None = None,
    config: object | None = None,
    timeout: float | None = None,
) -> "BaseChatModel":
    """Construct the chat client for a run or title request without invoking it."""
    settings = resolve_llm_config(
        model=model, temperature=temperature, source=source, base_url=base_url, api_key=api_key, config=config
    )
    provider = settings.source
    seconds = _timeout(timeout)
    streaming = os.getenv("BIOMNI_ENABLE_A1_TOKEN_STREAMING", "").strip().lower() in {
        "true",
        "1",
        "yes",
        "on",
        "y",
        "t",
    }
    stops = stop_sequences if settings.supports_stop and stop_sequences else None
    key = settings.api_key if settings.api_key != "EMPTY" else None
    default_endpoint = os.getenv("BIOMNI_CUSTOM_BASE_URL", "").strip()
    # RuntimeConfig passes the global Custom pair to the title and run factories.
    if (
        key
        and key == os.getenv("BIOMNI_CUSTOM_API_KEY")
        and (not default_endpoint or settings.base_url != default_endpoint)
    ):
        raise ValueError("BIOMNI_CUSTOM_API_KEY requires its configured BIOMNI_CUSTOM_BASE_URL")
    options: dict[str, Any] = {"model": settings.model, "temperature": settings.temperature}

    if provider == "Ollama":
        from langchain_ollama import ChatOllama

        client_kwargs: dict[str, Any] = {"timeout": seconds}
        if key:
            client_kwargs["headers"] = {"Authorization": f"Bearer {key}"}
        elif settings.base_url and os.getenv("OLLAMA_API_KEY") and settings.base_url != os.getenv("OLLAMA_HOST"):
            raise ValueError("Ollama requires an explicit api_key for a custom base_url")
        return ChatOllama(
            **options,
            base_url=settings.base_url,
            stop=stops,
            disable_streaming=not streaming,
            client_kwargs=client_kwargs,
        )

    if provider == "Bedrock":
        from botocore.config import Config
        from langchain_aws import ChatBedrockConverse

        return ChatBedrockConverse(
            **options,
            disable_streaming=not streaming,
            stop_sequences=stops,
            region_name=os.getenv("AWS_REGION", "us-east-1"),
            config=Config(connect_timeout=seconds, read_timeout=seconds, retries={"max_attempts": 1}),
        )

    options.update(streaming=streaming, stop_sequences=stops, max_retries=1)
    if settings.base_url and provider in ("OpenAI", "Anthropic", "Gemini", "Groq"):
        if not key:
            raise ValueError(f"{provider} requires an explicit api_key for a custom base_url")
        options["base_url"] = settings.base_url
    if key:
        options["api_key"] = key
    if provider == "Anthropic":
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(**options, max_tokens=8192, default_request_timeout=seconds)

    options["timeout"] = seconds
    if provider == "AzureOpenAI":
        from langchain_openai import AzureChatOpenAI

        deployment = options.pop("model").removeprefix("azure-")
        # The SDK otherwise falls back to OPENAI_API_KEY for Azure.
        endpoint = os.getenv("AZURE_OPENAI_ENDPOINT") or os.getenv("OPENAI_ENDPOINT")
        if settings.base_url and settings.base_url != endpoint and not key:
            raise ValueError("AzureOpenAI requires an explicit api_key for a custom base_url")
        options["api_key"] = key or os.getenv("AZURE_OPENAI_API_KEY")
        if key:
            options["azure_ad_token"] = None
        if endpoint := settings.base_url or endpoint:
            options["azure_endpoint"] = endpoint
        return AzureChatOpenAI(**options, azure_deployment=deployment, openai_api_version="2024-12-01-preview")

    if provider == "Custom":
        if not settings.base_url or not settings.base_url.strip():
            raise ValueError("Custom models require a base_url")
        use_headers = not default_endpoint or settings.base_url == default_endpoint
        options.update(
            base_url=settings.base_url,
            api_key=settings.api_key,
            max_tokens=8192,
            default_headers=build_custom_headers() if use_headers else None,
        )
        return _CustomChat(**options)

    if provider in ("Gemini", "Groq"):
        variable = f"{provider.upper()}_API_KEY"
        if not (token := key or os.getenv(variable)):
            raise ValueError(f"{provider} requires {variable} or an explicit api_key")
        options["api_key"] = token
        options["base_url"] = settings.base_url or (
            "https://generativelanguage.googleapis.com/v1beta/openai/"
            if provider == "Gemini"
            else "https://api.groq.com/openai/v1"
        )
    if settings.requires_responses:
        options["temperature"] = None
        return _ResponsesChat(**options, use_responses_api=True, output_version="v0")
    return ChatOpenAI(**options)
