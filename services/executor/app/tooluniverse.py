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
from pathlib import Path
from typing import Any

from services.tooluniverse_mcp import query_protein_function

_COMMAND_ENV = "BIOMNI_TOOLUNIVERSE_COMMAND"
_TIMEOUT_ENV = "BIOMNI_TOOLUNIVERSE_TIMEOUT_SECONDS"
_DEFAULT_TIMEOUT_SECONDS = 60
_EVIDENCE_ROOT = Path("results") / "tooluniverse"


def _configured_command() -> tuple[str, ...] | None:
    if os.environ.get("BIOMNI_TOOLUNIVERSE_ENABLED", "").strip().lower() not in {"1", "true", "yes", "on"}:
        return None
    raw = os.environ.get(_COMMAND_ENV, "").strip()
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        raise RuntimeError("ToolUniverse provider configuration is invalid") from None
    if not isinstance(value, list) or not value or not all(isinstance(item, str) and item for item in value):
        raise RuntimeError("ToolUniverse provider command must be a non-empty JSON argument array")
    return tuple(value)


def _timeout_seconds() -> int:
    raw = os.environ.get(_TIMEOUT_ENV, str(_DEFAULT_TIMEOUT_SECONDS))
    try:
        value = int(raw)
    except ValueError:
        raise RuntimeError("ToolUniverse provider timeout is invalid") from None
    if not 1 <= value <= 300:
        raise RuntimeError("ToolUniverse provider timeout must be between 1 and 300 seconds")
    return value


def _write_evidence(result: dict[str, Any]) -> dict[str, Any]:
    """Persist bounded provenance metadata in the current Executor workspace.

    The external response body is deliberately not copied into the artifact:
    the returned value remains available to the model, while the archived file
    records only the source identity, request hash, response hash, and status.
    """

    if result.get("status") == "disabled":
        return result
    run_id = str(result.get("run_id") or "executor-provider-call")
    accession = str(result.get("arguments", {}).get("accession") or "accession")
    target = Path.cwd() / _EVIDENCE_ROOT / run_id / f"{accession}.json"
    record_keys = (
        "provider_target",
        "target_provider_release",
        "provider_version_verified",
        "result_semantics_verified",
        "tool",
        "run_id",
        "arguments",
        "arguments_sha256",
        "record_url_hint",
        "observed_at",
        "status",
        "error_code",
        "server_reported",
        "protocol_version",
        "response_sha256",
        "response_bytes",
    )
    record = {key: result[key] for key in record_keys if key in result}
    temporary: Path | None = None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(f"{target.suffix}.tmp")
        temporary.write_text(json.dumps(record, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n")
        temporary.replace(target)
    except (OSError, TypeError, ValueError) as exc:
        # A provider result is still useful when the workspace cannot archive
        # it. Make the gap explicit instead of turning it into a false success.
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
        return {**result, "evidence_artifact_error": type(exc).__name__}
    return {**result, "evidence_artifact_path": str(target.relative_to(Path.cwd()))}


def query_uniprot_function(accession: str, *, run_id: str | None = None) -> dict[str, Any]:
    """Look up one public UniProt accession through the configured provider."""

    command = _configured_command()
    current_run_id = os.environ.get("BIOMNI_RUN_ID")
    if current_run_id and run_id is not None and run_id != current_run_id:
        raise ValueError("run_id must match the current Executor run")
    effective_run_id = current_run_id or run_id or "executor-provider-call"
    result = asyncio.run(
        query_protein_function(
            accession=accession,
            run_id=effective_run_id,
            command=command,
            timeout_seconds=_timeout_seconds() if command else _DEFAULT_TIMEOUT_SECONDS,
        )
    )
    return _write_evidence(result)
