"""Execution runner seam for A1 legacy execution blocks."""

from __future__ import annotations

from typing import TYPE_CHECKING

from biomni.agent.context_budget import ExecutionOutcome, format_execution_output_for_context

if TYPE_CHECKING:
    from collections.abc import Callable

    from biomni.agent.execution_blocks import A1ExecutionBlock


def truncate_execution_output_for_context(
    result: str,
    *,
    workspace_path: str | None = None,
    step_index: int = 1,
    run_id: str | None = None,
) -> str:
    """Keep A1 observations within the context budget while preserving error tails."""
    return format_execution_output_for_context(
        stdout=result,
        stderr="",
        exit_code=0,
        workspace_path=workspace_path,
        step_index=step_index,
        run_id=run_id,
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
    workspace_path: str | None = None,
    step_index: int = 1,
    run_id: str | None = None,
    skip_truncation: bool = False,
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
    if isinstance(result, ExecutionOutcome):
        return format_execution_output_for_context(
            stdout=result.stdout,
            stderr=result.stderr,
            exit_code=result.exit_code,
            workspace_path=workspace_path,
            step_index=step_index,
            run_id=run_id,
        )
    if skip_truncation:
        return str(result)
    return truncate_execution_output_for_context(
        str(result),
        workspace_path=workspace_path,
        step_index=step_index,
        run_id=run_id,
    )

