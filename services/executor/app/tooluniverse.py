"""The single opt-in ToolUniverse helper exposed inside an Executor worker.

The model may call :func:`query_uniprot_function`, but it cannot choose the
provider command. The command is administrator-only process configuration.
The helper never accepts a workspace path, file content, URL, or arbitrary
MCP tool name.
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any

from services.tooluniverse_mcp import query_protein_function

_COMMAND_ENV = "BIOMNI_TOOLUNIVERSE_COMMAND"
_TIMEOUT_ENV = "BIOMNI_TOOLUNIVERSE_TIMEOUT_SECONDS"
_DEFAULT_TIMEOUT_SECONDS = 60


def _configured_command() -> tuple[str, ...] | None:
    raw = os.environ.get(_COMMAND_ENV)
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError("ToolUniverse provider configuration is invalid") from exc
    if not isinstance(value, list) or not value or not all(isinstance(item, str) and item for item in value):
        raise RuntimeError("ToolUniverse provider command must be a non-empty JSON argument array")
    return tuple(value)


def _timeout_seconds() -> int:
    raw = os.environ.get(_TIMEOUT_ENV, str(_DEFAULT_TIMEOUT_SECONDS))
    try:
        value = int(raw)
    except ValueError as exc:
        raise RuntimeError("ToolUniverse provider timeout is invalid") from exc
    if not 1 <= value <= 300:
        raise RuntimeError("ToolUniverse provider timeout must be between 1 and 300 seconds")
    return value


def query_uniprot_function(accession: str, *, run_id: str | None = None) -> dict[str, Any]:
    """Look up one public UniProt accession through the configured provider."""

    command = _configured_command()
    effective_run_id = run_id or os.environ.get("BIOMNI_RUN_ID") or "executor-provider-call"
    return asyncio.run(
        query_protein_function(
            accession=accession,
            run_id=effective_run_id,
            command=command,
            timeout_seconds=_timeout_seconds(),
        )
    )
