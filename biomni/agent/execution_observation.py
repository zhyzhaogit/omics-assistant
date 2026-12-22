"""Observation capture seam for A1 legacy execution results."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable


@dataclass(frozen=True, slots=True)
class A1ExecutionObservation:
    """A rendered observation plus metadata needed by reports/artifacts."""

    observation_content: str
    execution_entry: dict[str, Any]


def _copy_captured_plots(
    get_captured_plots: Callable[[], Iterable[str]] | None,
    warn: Callable[[str], None],
) -> list[str]:
    if get_captured_plots is None:
        return []
    try:
        return list(get_captured_plots())
    except Exception as exc:  # pragma: no cover - exact exception type is backend-specific
        warn(f"Warning: Could not capture plots from execution: {exc}")
        return []


def build_a1_execution_observation(
    *,
    result: str,
    triggering_message: str,
    get_captured_plots: Callable[[], Iterable[str]] | None = None,
    now: Callable[[], datetime] = datetime.now,
    warn: Callable[[str], None] = print,
) -> A1ExecutionObservation:
    """Build the legacy ``<observation>`` message and execution metadata.

    This isolates the non-LLM side effects of A1's execute node so plot capture and
    report metadata can evolve without rewriting the LangGraph closure.
    """
    execution_plots = _copy_captured_plots(get_captured_plots, warn)
    return A1ExecutionObservation(
        observation_content=f"<observation>{result}</observation>",
        execution_entry={
            "triggering_message": triggering_message,
            "images": execution_plots,
            "timestamp": now().isoformat(),
        },
    )


def append_a1_execution_observation(
    execution_results: list[dict[str, Any]],
    *,
    result: str,
    triggering_message: str,
    get_captured_plots: Callable[[], Iterable[str]] | None = None,
    now: Callable[[], datetime] = datetime.now,
    warn: Callable[[str], None] = print,
) -> str:
    """Append execution metadata and return the rendered observation content."""
    observation = build_a1_execution_observation(
        result=result,
        triggering_message=triggering_message,
        get_captured_plots=get_captured_plots,
        now=now,
        warn=warn,
    )
    execution_results.append(observation.execution_entry)
    return observation.observation_content
