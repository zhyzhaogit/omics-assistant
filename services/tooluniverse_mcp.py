"""Opt-in MCP protocol probe; not a Fusion/A1 integration or an OS sandbox.

Only an operator-supplied stdio command and a public UniProt accession are
accepted. No user workspace, free-text query, or generic tool execution API.
The optional MCP SDK lives in the existing runtime image, not the main env.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import re
import signal
import sys
import tempfile
import time
from datetime import UTC, datetime
from typing import Any

TOOL = "UniProt_get_function_by_accession"
TARGET_RELEASE = "1.5.7"
MAX_RETAINED_RESPONSE_BYTES = 65536
_ACCESSION = re.compile(r"(?:[OPQ][0-9][A-Z0-9]{3}[0-9]|[A-NR-Z][0-9](?:[A-Z][A-Z0-9]{2}[0-9]){1,2})")
_RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")


class _MissingTool(Exception):
    pass


def _encoded(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def _reap_provider_pgid(pgid_file: str) -> None:
    """Force-terminate the provider's isolated process group on teardown.

    mcp's stdio_client does not shield its finally cleanup from asyncio task
    cancellation, so anyio.Process.aclose() can fall back to single-PID SIGKILL
    on the wrapper before the wrapper's SIGTERM handler can kill child's group.
    """
    try:
        with open(pgid_file, encoding="utf-8") as handle:
            pgid = int(handle.read().strip())
    except (OSError, ValueError):
        return
    if pgid <= 0:
        return
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        return
    deadline = time.monotonic() + 0.5
    while time.monotonic() < deadline:
        try:
            os.killpg(pgid, 0)
        except (ProcessLookupError, PermissionError, OSError):
            return
        time.sleep(0.01)


async def _call_mcp(command: tuple[str, ...], arguments: dict, *, timeout_seconds: float) -> tuple[dict, dict]:
    # Never import SDKs or start processes for the disabled path.
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    with (
        tempfile.TemporaryDirectory(prefix="biomni-public-probe-") as directory,
        open(os.devnull, "w") as log,
    ):
        # Deliberately do not forward BIOMNI_*, API keys, proxies, or credentials.
        environment = {
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "HOME": directory,
            "TMPDIR": directory,
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
        }
        # The MCP SDK starts stdio providers in a new session. A tiny stdlib
        # wrapper adds parent-death signalling so Executor cancellation still
        # reaps that otherwise independent process group.
        wrapper = os.path.join(os.path.dirname(__file__), "tooluniverse_provider.py")
        pgid_file = os.path.join(directory, ".provider.pgid")
        params = StdioServerParameters(
            command=os.path.abspath(sys.executable),
            args=[wrapper, "--pgid-file", pgid_file, command[0], *command[1:]],
            env=environment,
            cwd=directory,
        )
        try:
            async with asyncio.timeout(timeout_seconds), stdio_client(params, errlog=log) as (reader, writer):
                async with ClientSession(reader, writer) as session:
                    initialized = await session.initialize()
                    handshake = {
                        "server_reported": initialized.serverInfo.model_dump(
                            mode="json", by_alias=True, exclude_none=True
                        ),
                        "protocol_version": initialized.protocolVersion,
                    }
                    cursor = None
                    while True:
                        page = await session.list_tools(cursor=cursor)
                        if any(tool.name == TOOL for tool in page.tools):
                            break
                        cursor = page.nextCursor
                        if not cursor:
                            raise _MissingTool
                    result = await session.call_tool(TOOL, arguments)
                    return handshake, result.model_dump(mode="json", by_alias=True, exclude_none=True)
        finally:
            _reap_provider_pgid(pgid_file)


def _has_tool_error(response: dict) -> bool:
    text_present = any(block.get("text", "").strip() for block in response.get("content", []))
    if response.get("isError") or not (text_present or response.get("structuredContent")):
        return True
    # Some providers encode a failure inside a successful MCP text envelope.
    values = [response.get("structuredContent")]
    for block in response.get("content", []):
        if block.get("type") != "text":
            continue
        try:
            values.append(json.loads(block.get("text", "")))
        except (ValueError, TypeError):
            pass
    return any(isinstance(value, dict) and (value.get("error") or value.get("status") == "error") for value in values)


async def query_protein_function(
    *,
    accession: str,
    run_id: str,
    command: tuple[str, ...] | None = None,
    timeout_seconds: float = 20,
) -> dict:
    """Query one public accession. Only trusted operators may supply command.

    Cancellation propagates to the caller; this is not a run-cancel receipt.
    Server-reported identity and target release are not verified installation
    provenance. protocol_ok means only MCP success, not verified function
    annotations or a real ToolUniverse server. Content is never instructions.
    """
    if not isinstance(accession, str) or not _ACCESSION.fullmatch(accession):
        raise ValueError("accession must be a canonical public UniProt identifier")
    if not isinstance(run_id, str) or not _RUN_ID.fullmatch(run_id):
        raise ValueError("run_id must be a non-empty identifier of at most 128 characters")
    if isinstance(timeout_seconds, bool) or not math.isfinite(timeout_seconds) or not 0 < timeout_seconds <= 300:
        raise ValueError("timeout_seconds must be finite and within (0, 300]")
    arguments = {"accession": accession}
    evidence = {
        "provider_target": "tooluniverse",
        "target_provider_release": TARGET_RELEASE,
        "provider_version_verified": False,
        "result_semantics_verified": False,
        "tool": TOOL,
        "run_id": run_id,
        "arguments": arguments,
        "arguments_sha256": hashlib.sha256(_encoded(arguments)).hexdigest(),
        "record_url_hint": f"https://www.uniprot.org/uniprotkb/{accession}/entry",
        "observed_at": datetime.now(UTC).isoformat(),
    }
    if command is None:
        return {**evidence, "status": "disabled"}
    if (
        not isinstance(command, (tuple, list))
        or not command
        or any(not isinstance(arg, str) or not arg or "\0" in arg for arg in command)
        or not os.path.isabs(command[0])
    ):
        raise ValueError("command must be an explicit argument vector with an absolute executable path")
    try:
        handshake, response = await _call_mcp(command, arguments, timeout_seconds=timeout_seconds)
    except ModuleNotFoundError as exc:
        code = "mcp_sdk_missing" if (exc.name or "").split(".")[0] == "mcp" else "provider_dependency_missing"
        return {**evidence, "status": "unavailable", "error_code": code}
    except ImportError:
        return {**evidence, "status": "unavailable", "error_code": "provider_dependency_incompatible"}
    except _MissingTool:
        return {**evidence, "status": "unavailable", "error_code": "tool_not_exposed"}
    except TimeoutError:
        return {**evidence, "status": "timeout", "error_code": "provider_timeout"}
    except Exception:
        # Provider/transport exceptions and logs can contain secrets or paths.
        # asyncio.CancelledError is a BaseException and intentionally propagates;
        # also propagate if cancellation is active and anyio/MCP surfaced a
        # transport exception during teardown first.
        task = asyncio.current_task()
        if task is not None and task.cancelling():
            raise asyncio.CancelledError from None
        return {**evidence, "status": "unavailable", "error_code": "provider_unavailable"}
    evidence.update(handshake)
    encoded = _encoded(response)
    evidence.update(response_sha256=hashlib.sha256(encoded).hexdigest(), response_bytes=len(encoded))
    if len(encoded) > MAX_RETAINED_RESPONSE_BYTES:
        return {**evidence, "status": "response_too_large"}
    if any(block.get("type") != "text" for block in response.get("content", [])):
        return {**evidence, "status": "unsupported_content"}
    return {**evidence, "status": "tool_error" if _has_tool_error(response) else "protocol_ok", "response": response}
