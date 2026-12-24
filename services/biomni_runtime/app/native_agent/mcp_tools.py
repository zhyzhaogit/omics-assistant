"""Direct LangChain StructuredTool bindings for configured stdio MCP servers."""

from __future__ import annotations

import hashlib
import json
import re
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from langchain_core.tools import StructuredTool

from services.mcp_registry import (
    McpServerSpec,
    call_registered_mcp_tool,
    list_registered_mcp_tools_sync,
    load_mcp_registry_from_env,
)

if TYPE_CHECKING:
    from collections.abc import Callable

_SAFE_TOOL_NAME_RE = re.compile(r"[^a-zA-Z0-9_-]+")
_MAX_TOOL_NAME_CHARS = 64
_MAX_MCP_TOOL_OUTPUT_CHARS = 16_000


def _sanitize_tool_name(server_name: str, tool_name: str) -> str:
    raw = f"mcp__{server_name}__{tool_name}"
    cleaned = _SAFE_TOOL_NAME_RE.sub("_", raw).strip("_")
    if not cleaned:
        return "mcp_tool"
    if len(cleaned) <= _MAX_TOOL_NAME_CHARS:
        return cleaned
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:8]
    prefix = cleaned[: _MAX_TOOL_NAME_CHARS - len(digest) - 1].rstrip("_")
    return f"{prefix}_{digest}"


def _missing_required_args(input_schema: dict[str, Any], kwargs: dict[str, Any]) -> list[str]:
    required = input_schema.get("required")
    if not isinstance(required, list):
        return []
    return [key for key in required if isinstance(key, str) and (key not in kwargs or kwargs[key] is None)]


def _response_is_error(payload: dict[str, Any]) -> bool:
    if payload.get("isError") is True:
        return True
    nested = payload.get("result")
    return isinstance(nested, dict) and nested.get("isError") is True


def _format_mcp_result(payload: dict[str, Any]) -> str:
    rendered = json.dumps(payload, ensure_ascii=False, indent=2)
    if len(rendered) > _MAX_MCP_TOOL_OUTPUT_CHARS:
        return rendered[:_MAX_MCP_TOOL_OUTPUT_CHARS] + "\n... [MCP response truncated]"
    return rendered


def _make_mcp_tool(
    spec: McpServerSpec,
    tool_schema: dict[str, Any],
    *,
    emit_event: Callable[[dict[str, Any]], None] | None = None,
    sync_caller: Callable[[McpServerSpec, str, dict[str, Any]], dict[str, Any]] | None = None,
) -> StructuredTool:
    remote_name = str(tool_schema["name"])
    bound_name = _sanitize_tool_name(spec.name, remote_name)
    description = str(tool_schema.get("description") or f"MCP tool {remote_name} on server {spec.name}.").strip()
    if spec.description:
        description = f"{description} (MCP server: {spec.name})"
    input_schema = tool_schema.get("inputSchema")
    if not isinstance(input_schema, dict) or input_schema.get("type") != "object":
        input_schema = {"type": "object", "properties": {}}

    def _emit_start(call_id: str, kwargs: dict[str, Any]) -> None:
        if emit_event is not None:
            emit_event(
                {
                    "type": "tool_call_started",
                    "content": json.dumps(
                        {"server": spec.name, "tool": remote_name, "arguments": kwargs}, ensure_ascii=False
                    ),
                    "metadata": {
                        "tool_name": bound_name,
                        "tool_call_id": call_id,
                        "mcp_server": spec.name,
                        "mcp_tool": remote_name,
                    },
                }
            )

    def _emit_finish(call_id: str, text: str, ok: bool) -> None:
        if emit_event is not None:
            emit_event(
                {
                    "type": "tool_result",
                    "content": text,
                    "metadata": {
                        "tool_name": bound_name,
                        "tool_call_id": call_id,
                        "mcp_server": spec.name,
                        "mcp_tool": remote_name,
                        "ok": ok,
                    },
                }
            )

    def _invoke(**kwargs: Any) -> str:
        call_id = f"mcp-{uuid4().hex[:12]}"
        _emit_start(call_id, kwargs)
        missing = _missing_required_args(input_schema, kwargs)
        if missing:
            text = f"ERROR: MCP tool `{spec.name}.{remote_name}` missing required argument(s): {', '.join(missing)}"
            _emit_finish(call_id, text, False)
            return text
        try:
            if sync_caller is not None:
                response = sync_caller(spec, remote_name, kwargs)
            else:
                from services.mcp_registry import _SESSION_POOL

                response = _SESSION_POOL.call_sync(spec, remote_name, kwargs)
            rendered = _format_mcp_result(response)
            if isinstance(response, dict) and _response_is_error(response):
                text = f"ERROR: MCP tool `{spec.name}.{remote_name}` returned an error:\n{rendered}"
                ok = False
            else:
                text = rendered
                ok = True
        except Exception as exc:
            text = f"ERROR: MCP tool `{spec.name}.{remote_name}` failed: {exc}"
            ok = False
        _emit_finish(call_id, text, ok)
        return text

    async def _ainvoke(**kwargs: Any) -> str:
        if sync_caller is not None:
            return _invoke(**kwargs)
        call_id = f"mcp-{uuid4().hex[:12]}"
        _emit_start(call_id, kwargs)
        missing = _missing_required_args(input_schema, kwargs)
        if missing:
            text = f"ERROR: MCP tool `{spec.name}.{remote_name}` missing required argument(s): {', '.join(missing)}"
            _emit_finish(call_id, text, False)
            return text
        try:
            response = await call_registered_mcp_tool(spec, remote_name, kwargs)
            rendered = _format_mcp_result(response)
            if isinstance(response, dict) and _response_is_error(response):
                text = f"ERROR: MCP tool `{spec.name}.{remote_name}` returned an error:\n{rendered}"
                ok = False
            else:
                text = rendered
                ok = True
        except Exception as exc:
            text = f"ERROR: MCP tool `{spec.name}.{remote_name}` failed: {exc}"
            ok = False
        _emit_finish(call_id, text, ok)
        return text

    return StructuredTool(
        name=bound_name,
        description=description,
        args_schema=input_schema,
        func=_invoke,
        coroutine=_ainvoke,
    )


def build_mcp_tools(
    *,
    registry: dict[str, McpServerSpec] | None = None,
    emit_event: Callable[[dict[str, Any]], None] | None = None,
    list_tools_fn: Callable[[McpServerSpec], dict[str, Any]] | None = None,
    call_tool_fn: Callable[[McpServerSpec, str, dict[str, Any]], dict[str, Any]] | None = None,
) -> tuple[list[StructuredTool], list[str]]:
    """Discover and bind whitelisted MCP tools as native StructuredTools.

    Returns ``(bound_tools, warnings)``. If ``mcp`` is not installed in the
    runtime image or a configured server fails discovery, records a warning
    instead of aborting the agent run.
    """
    try:
        effective_registry = registry if registry is not None else load_mcp_registry_from_env()
    except ValueError as exc:
        return [], [f"MCP configuration error: {exc}"]
    if not effective_registry:
        return [], []

    lister = list_tools_fn or list_registered_mcp_tools_sync
    tools: list[StructuredTool] = []
    warnings: list[str] = []
    seen_names: set[str] = set()

    for spec in effective_registry.values():
        try:
            listed = lister(spec)
        except ImportError:
            warnings.append(f"MCP package is not installed in runtime; skipped server `{spec.name}`.")
            break
        except Exception as exc:
            warnings.append(f"Failed to discover tools for MCP server `{spec.name}`: {exc}")
            continue
        raw_tools = listed.get("tools") if isinstance(listed, dict) else []
        for tool_schema in raw_tools or []:
            if not isinstance(tool_schema, dict) or not isinstance(tool_schema.get("name"), str):
                continue
            remote_name = tool_schema["name"]
            if not spec.allows_tool(remote_name):
                continue
            tool = _make_mcp_tool(spec, tool_schema, emit_event=emit_event, sync_caller=call_tool_fn)
            if tool.name in seen_names:
                continue
            seen_names.add(tool.name)
            tools.append(tool)
    return tools, warnings
