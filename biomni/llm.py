import os
from typing import TYPE_CHECKING, Optional

from langchain_core.language_models.chat_models import BaseChatModel

from biomni.llm_config import ALLOWED_SOURCES, SourceType, build_custom_headers, resolve_llm_config

__all__ = ["ALLOWED_SOURCES", "DEFAULT_LLM_TIMEOUT_SECONDS", "SourceType", "get_llm"]

DEFAULT_LLM_TIMEOUT_SECONDS = 180.0
DEFAULT_LLM_SDK_MAX_RETRIES = 1

if TYPE_CHECKING:
    from biomni.config import BiomniConfig


def _token_streaming_enabled() -> bool:
    value = os.getenv("BIOMNI_ENABLE_A1_TOKEN_STREAMING", "")
    return value.strip().lower() in {"1", "true", "yes", "on", "y", "t"}


def _resolve_llm_timeout_seconds(timeout: float | None = None) -> float:
    if timeout is not None and timeout > 0:
        return float(timeout)
    raw = os.getenv("BIOMNI_LLM_TIMEOUT_SECONDS", "").strip()
    if raw:
        try:
            parsed = float(raw)
        except ValueError:
            parsed = 0.0
        if parsed > 0:
            return parsed
    return DEFAULT_LLM_TIMEOUT_SECONDS


def _supports_stop_sequences(model: str) -> bool:
    """Return False for reasoning models where XML stop sequences halt mid-thought."""
    normalized = model.strip().lower()
    if normalized.startswith(("gpt-5", "gpt-6", "o1", "o3", "o4")):
        return False
    return not any(token in normalized for token in ("reasoner", "thinking", "deepseek-r1", "qwq"))


def _extract_reasoning_text(raw: object) -> str | None:
    if not isinstance(raw, dict):
        return None
    value = raw.get("reasoning_content") or raw.get("reasoning")
    return value if isinstance(value, str) and value else None


def _build_reasoning_aware_chat_openai(base_cls: type[BaseChatModel]) -> type[BaseChatModel]:
    class _ReasoningAwareChatOpenAI(base_cls):  # type: ignore[valid-type, misc]
        def _convert_chunk_to_generation_chunk(
            self,
            chunk: dict,
            default_chunk_class: type,
            base_generation_info: dict | None,
        ):
            gen_chunk = super()._convert_chunk_to_generation_chunk(chunk, default_chunk_class, base_generation_info)
            if gen_chunk is not None:
                choices = chunk.get("choices") or chunk.get("chunk", {}).get("choices") or []
                if choices and isinstance(choices[0], dict):
                    reasoning = _extract_reasoning_text(choices[0].get("delta"))
                    if reasoning:
                        gen_chunk.message.additional_kwargs["reasoning_content"] = reasoning
            return gen_chunk

        def _create_chat_result(self, response, generation_info=None):
            result = super()._create_chat_result(response, generation_info=generation_info)
            if isinstance(response, dict):
                raw_choices = response.get("choices") or []
            elif hasattr(response, "model_dump"):
                raw_choices = response.model_dump(warnings=False).get("choices") or []
            else:
                raw_choices = []
            for gen, raw_choice in zip(result.generations, raw_choices, strict=False):
                if isinstance(raw_choice, dict):
                    reasoning = _extract_reasoning_text(raw_choice.get("message"))
                    if reasoning:
                        gen.message.additional_kwargs["reasoning_content"] = reasoning
            return result

    return _ReasoningAwareChatOpenAI



def get_llm(
    model: str | None = None,
    temperature: float | None = None,
    stop_sequences: list[str] | None = None,
    source: SourceType | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    config: Optional["BiomniConfig"] = None,
    timeout: float | None = None,
) -> BaseChatModel:
    """
    Get a language model instance based on the specified model name and source.
    This function supports models from OpenAI, Azure OpenAI, Anthropic, Ollama, Gemini, Bedrock, and custom model serving.
    Args:
        model (str): The model name to use
        temperature (float): Temperature setting for generation
        stop_sequences (list): Sequences that will stop generation
        source (str): Source provider: "OpenAI", "AzureOpenAI", "Anthropic", "Ollama", "Gemini", "Bedrock", or "Custom"
                      If None, will attempt to auto-detect from model name
        base_url (str): The base URL for custom model serving (e.g., "http://localhost:8000/v1"), default is None
        api_key (str): The API key for the custom llm
        config (BiomniConfig): Optional configuration object. If provided, unspecified parameters will use config values
    """
    resolved = resolve_llm_config(
        model=model,
        temperature=temperature,
        source=source,
        base_url=base_url,
        api_key=api_key,
        config=config,
    )
    model = resolved.model
    temperature = resolved.temperature
    source = resolved.source
    base_url = resolved.base_url
    api_key = resolved.api_key
    streaming_enabled = _token_streaming_enabled()
    effective_stop_sequences = stop_sequences if (stop_sequences and _supports_stop_sequences(model)) else None
    effective_timeout = _resolve_llm_timeout_seconds(timeout)

    # Create appropriate model based on source
    if source == "OpenAI":
        try:
            from langchain_openai import ChatOpenAI
        except ImportError:
            raise ImportError(  # noqa: B904
                "langchain-openai package is required for OpenAI models. Install with: pip install langchain-openai"
            )
        # Newer OpenAI models (e.g., gpt-5-*) require the Responses API and may reject
        # legacy Chat Completions parameters like `stop`. Force Responses API when
        # using gpt-5 models to avoid 400 errors such as: "Unsupported parameter: 'stop'".
        use_responses = model.startswith("gpt-5")

        if use_responses:
            # Define a minimal subclass that drops the `stop` field when using the
            # Responses API, since certain models (gpt-5-*) reject it entirely.
            class _ChatOpenAIResponsesNoStop(ChatOpenAI):
                def _get_request_payload(self, input_, *, stop=None, **kwargs):  # type: ignore[override]
                    payload = super()._get_request_payload(input_, stop=stop, **kwargs)
                    try:
                        # If this call will use the Responses API, drop `stop` to avoid 400s.
                        if hasattr(self, "_use_responses_api") and self._use_responses_api(payload):  # type: ignore[attr-defined]
                            payload.pop("stop", None)
                            # Also drop temperature for gpt-5 models as they only support default value
                            payload.pop("temperature", None)
                    except Exception:
                        # Be conservative: if anything goes wrong, still remove `stop` and `temperature`.
                        payload.pop("stop", None)
                        payload.pop("temperature", None)
                    return payload

            return _ChatOpenAIResponsesNoStop(
                model=model,
                temperature=1,  # Set to default value for gpt-5, will be removed in payload
                stop_sequences=effective_stop_sequences,
                use_responses_api=True,
                output_version="v0",
                streaming=streaming_enabled,
                timeout=effective_timeout,
                max_retries=DEFAULT_LLM_SDK_MAX_RETRIES,
            )
        else:
            return ChatOpenAI(
                model=model,
                temperature=temperature,
                stop_sequences=effective_stop_sequences,
                streaming=streaming_enabled,
                timeout=effective_timeout,
                max_retries=DEFAULT_LLM_SDK_MAX_RETRIES,
            )

    elif source == "AzureOpenAI":
        try:
            from langchain_openai import AzureChatOpenAI
        except ImportError:
            raise ImportError(  # noqa: B904
                "langchain-openai package is required for Azure OpenAI models. Install with: pip install langchain-openai"
            )
        API_VERSION = "2024-12-01-preview"
        model = model.replace("azure-", "")
        return AzureChatOpenAI(
            openai_api_key=os.getenv("OPENAI_API_KEY"),
            azure_endpoint=os.getenv("OPENAI_ENDPOINT"),
            azure_deployment=model,
            openai_api_version=API_VERSION,
            temperature=temperature,
            streaming=streaming_enabled,
            timeout=effective_timeout,
            max_retries=DEFAULT_LLM_SDK_MAX_RETRIES,
        )

    elif source == "Anthropic":
        try:
            from langchain_anthropic import ChatAnthropic
        except ImportError:
            raise ImportError(  # noqa: B904
                "langchain-anthropic package is required for Anthropic models. Install with: pip install langchain-anthropic"
            )

        # Ensure ANTHROPIC_API_KEY is loaded from bash_profile if not in environment
        if not os.environ.get("ANTHROPIC_API_KEY"):
            try:
                import subprocess

                result = subprocess.run(
                    ["bash", "-c", "source ~/.bash_profile 2>/dev/null && echo $ANTHROPIC_API_KEY"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                if result.stdout.strip():
                    os.environ["ANTHROPIC_API_KEY"] = result.stdout.strip()
                    print("✓ Loaded ANTHROPIC_API_KEY from ~/.bash_profile")
            except Exception as e:
                print(f"Note: Could not load ANTHROPIC_API_KEY from bash_profile: {e}")

        return ChatAnthropic(
            model=model,
            temperature=temperature,
            max_tokens=8192,
            stop_sequences=effective_stop_sequences,
            streaming=streaming_enabled,
            default_request_timeout=effective_timeout,
            max_retries=DEFAULT_LLM_SDK_MAX_RETRIES,
        )

    elif source == "Gemini":
        # If you want to use ChatGoogleGenerativeAI, you need to pass the stop sequences upon invoking the model.
        # return ChatGoogleGenerativeAI(
        #     model=model,
        #     temperature=temperature,
        #     google_api_key=api_key,
        # )
        try:
            from langchain_openai import ChatOpenAI
        except ImportError:
            raise ImportError(  # noqa: B904
                "langchain-openai package is required for Gemini models. Install with: pip install langchain-openai"
            )
        return ChatOpenAI(
            model=model,
            temperature=temperature,
            api_key=os.getenv("GEMINI_API_KEY"),
            base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
            stop_sequences=effective_stop_sequences,
            streaming=streaming_enabled,
            timeout=effective_timeout,
            max_retries=DEFAULT_LLM_SDK_MAX_RETRIES,
        )

    elif source == "Groq":
        try:
            from langchain_openai import ChatOpenAI
        except ImportError:
            raise ImportError(  # noqa: B904
                "langchain-openai package is required for Groq models. Install with: pip install langchain-openai"
            )
        return ChatOpenAI(
            model=model,
            temperature=temperature,
            api_key=os.getenv("GROQ_API_KEY"),
            base_url="https://api.groq.com/openai/v1",
            stop_sequences=effective_stop_sequences,
            streaming=streaming_enabled,
            timeout=effective_timeout,
            max_retries=DEFAULT_LLM_SDK_MAX_RETRIES,
        )

    elif source == "Ollama":
        try:
            from langchain_ollama import ChatOllama
        except ImportError:
            raise ImportError(  # noqa: B904
                "langchain-ollama package is required for Ollama models. Install with: pip install langchain-ollama"
            )
        return ChatOllama(
            model=model,
            temperature=temperature,
            streaming=streaming_enabled,
        )

    elif source == "Bedrock":
        try:
            from langchain_aws import ChatBedrock
        except ImportError:
            raise ImportError(  # noqa: B904
                "langchain-aws package is required for Bedrock models. Install with: pip install langchain-aws"
            )
        return ChatBedrock(
            model=model,
            temperature=temperature,
            stop_sequences=effective_stop_sequences,
            region_name=os.getenv("AWS_REGION", "us-east-1"),
            streaming=streaming_enabled,
        )

    elif source == "Custom":
        try:
            from langchain_openai import ChatOpenAI
        except ImportError:
            raise ImportError(  # noqa: B904
                "langchain-openai package is required for custom models. Install with: pip install langchain-openai"
            )
        # Custom LLM serving such as SGLang. Must expose an openai compatible API.
        assert base_url is not None, "base_url must be provided for customly served LLMs"
        default_headers = build_custom_headers()
        client_cls = _build_reasoning_aware_chat_openai(ChatOpenAI) if isinstance(ChatOpenAI, type) else ChatOpenAI
        llm = client_cls(
            model=model,
            temperature=temperature,
            max_tokens=8192,
            stop_sequences=effective_stop_sequences,
            base_url=base_url,
            api_key=api_key,
            default_headers=default_headers,
            streaming=streaming_enabled,
            timeout=effective_timeout,
            max_retries=DEFAULT_LLM_SDK_MAX_RETRIES,
        )
        return llm

    else:
        raise ValueError(
            f"Invalid source: {source}. Valid options are 'OpenAI', 'AzureOpenAI', 'Anthropic', 'Gemini', 'Groq', 'Bedrock', or 'Ollama'"
        )
