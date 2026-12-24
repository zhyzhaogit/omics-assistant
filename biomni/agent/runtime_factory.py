from __future__ import annotations

import os
from dataclasses import dataclass

_TRUTHY = {"1", "true", "yes", "on", "y", "t"}
_FALSEY = {"0", "false", "no", "off", "n", "f"}


def parse_bool_env(value: str | None, *, default: bool = False) -> bool:
    if value is None or value == "":
        return default
    normalized = value.strip().lower()
    if normalized in _TRUTHY:
        return True
    if normalized in _FALSEY:
        return False
    return default


def _parse_timeout_seconds(value: str | None, *, default: int = 600) -> int:
    if value is None or value == "":
        return default
    try:
        return int(value)
    except ValueError:
        return default


@dataclass(frozen=True)
class A1RuntimeConfig:
    """Normalized runtime model settings loaded from the BIOMNI_* env contract."""

    llm: str = "gpt-4o"
    source: str = "OpenAI"
    base_url: str | None = None
    api_key: str | None = None
    path: str = "./data"
    timeout_seconds: int = 600
    commercial_mode: bool = False
    use_tool_retriever: bool = True
    load_datalake: bool = True

    @classmethod
    def from_env(cls) -> A1RuntimeConfig:
        """Read BIOMNI_* variables once and return normalized runtime settings."""
        return cls(
            llm=os.getenv("BIOMNI_LLM_MODEL") or os.getenv("BIOMNI_LLM") or "gpt-4o",
            source=os.getenv("BIOMNI_SOURCE") or "OpenAI",
            base_url=os.getenv("BIOMNI_CUSTOM_BASE_URL"),
            api_key=os.getenv("BIOMNI_CUSTOM_API_KEY"),
            path=os.getenv("BIOMNI_PATH") or "./data",
            timeout_seconds=_parse_timeout_seconds(
                os.getenv("BIOMNI_EXECUTOR_TIMEOUT_SECONDS") or os.getenv("BIOMNI_TIMEOUT_SECONDS"),
                default=600,
            ),
            commercial_mode=parse_bool_env(os.getenv("BIOMNI_COMMERCIAL_MODE"), default=False),
            use_tool_retriever=parse_bool_env(os.getenv("BIOMNI_USE_TOOL_RETRIEVER"), default=True),
            load_datalake=parse_bool_env(os.getenv("BIOMNI_LOAD_DATALAKE"), default=True),
        )
