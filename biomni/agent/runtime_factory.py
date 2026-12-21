from __future__ import annotations

import os
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from biomni.agent.a1 import A1

if TYPE_CHECKING:
    from collections.abc import Callable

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
    """Normalized Biomni A1 runtime settings from the shadow runtime env contract."""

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
        """Read BIOMNI_* variables once and return A1 constructor settings."""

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

    def to_a1_kwargs(self) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "llm": self.llm,
            "source": self.source,
            "base_url": self.base_url,
            "api_key": self.api_key,
            "path": self.path,
            "timeout_seconds": self.timeout_seconds,
            "commercial_mode": self.commercial_mode,
            "use_tool_retriever": self.use_tool_retriever,
        }
        if not self.load_datalake:
            kwargs["expected_data_lake_files"] = []
        return kwargs


def create_a1_factory(
    test_factory: Callable[[], Any] | None = None,
    available_libraries: frozenset[str] | None = None,
) -> Callable[[], Any]:
    """Create an A1 factory from environment variables.

    `OPENAI_API_KEY` style names are intentionally not used here. The runtime
    keeps Biomni's existing `BIOMNI_*` configuration contract, including custom
    OpenAI-compatible endpoints. ``available_libraries`` is the executor's
    reported package inventory (lower-cased); when provided, A1 filters its
    library catalog to packages the environment actually has.
    """
    if test_factory is not None:
        return test_factory

    def factory() -> A1:
        kwargs = A1RuntimeConfig.from_env().to_a1_kwargs()
        if available_libraries is not None:
            kwargs["available_libraries"] = available_libraries
        return A1(**kwargs)

    return factory
