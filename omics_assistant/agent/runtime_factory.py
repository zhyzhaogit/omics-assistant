from __future__ import annotations

import os
from dataclasses import dataclass


def _parse_timeout_seconds(value: str | None, *, default: int = 600) -> int:
    if value is None or value == "":
        return default
    try:
        return int(value)
    except ValueError:
        return default


@dataclass(frozen=True)
class RuntimeConfig:
    """Normalized runtime model settings loaded from the BIOMNI_* env contract."""

    llm: str = "gpt-4o"
    source: str = "OpenAI"
    base_url: str | None = None
    api_key: str | None = None
    timeout_seconds: int = 600

    @classmethod
    def from_env(cls) -> RuntimeConfig:
        """Read BIOMNI_* variables once and return normalized runtime settings."""
        return cls(
            llm=os.getenv("BIOMNI_LLM_MODEL") or os.getenv("BIOMNI_LLM") or "gpt-4o",
            source=os.getenv("BIOMNI_SOURCE") or "OpenAI",
            base_url=os.getenv("BIOMNI_CUSTOM_BASE_URL"),
            api_key=os.getenv("BIOMNI_CUSTOM_API_KEY"),
            timeout_seconds=_parse_timeout_seconds(
                os.getenv("BIOMNI_EXECUTOR_TIMEOUT_SECONDS") or os.getenv("BIOMNI_TIMEOUT_SECONDS"),
                default=600,
            ),
        )
