"""Execution runner seam for A1 legacy execution blocks."""

from __future__ import annotations

from collections.abc import Callable

from biomni.agent.execution_blocks import A1ExecutionBlock


_MAX_CONTEXT_OUTPUT_CHARS = 10000


def truncate_execution_output_for_context(result: str) -> str:
    """Keep A1 observations within the legacy context budget."""
    if len(result) <= _MAX_CONTEXT_OUTPUT_CHARS:
        return result
    return (
        "The output is too long to be added to context. Here are the first 10K characters...\n"
        + result[:_MAX_CONTEXT_OUTPUT_CHARS]
    )


def run_a1_execution_block(
    execution_block: A1ExecutionBlock,
    *,
    timeout_seconds: int,
    run_with_timeout_fn: Callable[..., str],
    python_runner: Callable[[str], str],
    r_runner: Callable[[str], str],
    bash_runner: Callable[[str], str],
    before_python: Callable[[], None] | None = None,
) -> str:
    """Run a parsed A1 execution block through the matching legacy runner."""
    if execution_block.language == "r":
        result = run_with_timeout_fn(r_runner, [execution_block.code], timeout=timeout_seconds)
    elif execution_block.language == "bash":
        result = run_with_timeout_fn(bash_runner, [execution_block.code], timeout=timeout_seconds)
    else:
        if before_python is not None:
            before_python()
        result = run_with_timeout_fn(python_runner, [execution_block.code], timeout=timeout_seconds)
    return truncate_execution_output_for_context(str(result))

