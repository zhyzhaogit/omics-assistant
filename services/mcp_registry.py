"""Generic stdio MCP server configuration and validated registry helper."""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_SERVER_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")
_MAX_TIMEOUT_SECONDS = 300.0
_MAX_RESPONSE_BYTES = 262_144


@dataclass(frozen=True, slots=True)
class McpServerSpec:
    """Validated stdio MCP server declaration."""

    name: str
    command: tuple[str, ...]
    allowed_tools: tuple[str, ...] | None = None
    timeout_seconds: float = 30.0
    description: str = ""

    def allows_tool(self, tool_name: str) -> bool:
        if self.allowed_tools is None:
            return True
        return tool_name in self.allowed_tools

    def public_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "command": list(self.command),
            "allowed_tools": list(self.allowed_tools) if self.allowed_tools is not None else None,
            "timeout_seconds": self.timeout_seconds,
            "description": self.description,
        }


def parse_mcp_servers_config(raw: str | None) -> dict[str, McpServerSpec]:
    """Parse BIOMNI_MCP_SERVERS JSON into validated server specs."""
    if not raw or not raw.strip():
        return {}
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid BIOMNI_MCP_SERVERS JSON: {exc}") from exc

    entries = payload.get("servers") if isinstance(payload, dict) else payload
    if not isinstance(entries, list):
        raise ValueError("BIOMNI_MCP_SERVERS must be a JSON list or an object with a 'servers' list")

    registry: dict[str, McpServerSpec] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Each MCP server entry must be a JSON object")
        name = entry.get("name")
        if not isinstance(name, str) or not _SERVER_NAME_RE.fullmatch(name):
            raise ValueError(f"Invalid MCP server name: {name!r}")
        if name in registry:
            raise ValueError(f"Duplicate MCP server name: {name}")

        command_raw = entry.get("command")
        if (
            not isinstance(command_raw, list)
            or not command_raw
            or any(not isinstance(part, str) or not part or "\x00" in part for part in command_raw)
        ):
            raise ValueError(f"Invalid MCP server command for {name}")

        allowed_raw = entry.get("allowed_tools")
        allowed_tools: tuple[str, ...] | None = None
        if allowed_raw is not None:
            if not isinstance(allowed_raw, list) or any(
                not isinstance(tool, str) or not tool.strip() for tool in allowed_raw
            ):
                raise ValueError(f"Invalid allowed_tools for {name}")
            allowed_tools = tuple(tool.strip() for tool in allowed_raw)

        timeout_raw = entry.get("timeout_seconds", 30.0)
        if isinstance(timeout_raw, bool) or not isinstance(timeout_raw, (int, float)):
            raise ValueError(f"Invalid timeout_seconds for {name}")
        timeout_seconds = float(timeout_raw)
        if timeout_seconds <= 0 or timeout_seconds > _MAX_TIMEOUT_SECONDS:
            raise ValueError(f"timeout_seconds for {name} must be in (0, {_MAX_TIMEOUT_SECONDS}]")

        description_raw = entry.get("description", "")
        if not isinstance(description_raw, str):
            raise ValueError(f"Invalid description for {name}")

        registry[name] = McpServerSpec(
            name=name,
            command=tuple(command_raw),
            allowed_tools=allowed_tools,
            timeout_seconds=timeout_seconds,
            description=description_raw.strip(),
        )
    return registry


def load_mcp_registry_from_env() -> dict[str, McpServerSpec]:
    """Load configured MCP servers from BIOMNI_MCP_SERVERS or BIOMNI_MCP_CONFIG_PATH."""
    inline = os.environ.get("BIOMNI_MCP_SERVERS")
    if inline and inline.strip():
        return parse_mcp_servers_config(inline)
    config_path = os.environ.get("BIOMNI_MCP_CONFIG_PATH", "").strip()
    if config_path:
        path = Path(config_path)
        if not path.is_file():
            raise ValueError(f"BIOMNI_MCP_CONFIG_PATH does not exist: {config_path}")
        return parse_mcp_servers_config(path.read_text(encoding="utf-8"))
    return {}


async def call_registered_mcp_tool(
    spec: McpServerSpec,
    tool_name: str,
    arguments: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Invoke a whitelisted tool on a configured stdio MCP server safely."""
    if not spec.allows_tool(tool_name):
        raise PermissionError(f"Tool {tool_name!r} is not allowed for MCP server {spec.name!r}")

    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    wrapper = Path(__file__).with_name("tooluniverse_provider.py")
    repo_root = str(Path(__file__).resolve().parent.parent)
    py_bin_dir = str(Path(sys.executable).resolve().parent)
    with (
        tempfile.TemporaryDirectory(prefix=f"biomni-mcp-{spec.name}-") as directory,
        open(os.devnull, "w", encoding="utf-8") as log,
    ):
        environment = {
            "PATH": f"{py_bin_dir}:/usr/local/bin:/usr/bin:/bin",
            "PYTHONPATH": os.environ.get("PYTHONPATH") or repo_root,
            "HOME": directory,
            "TMPDIR": directory,
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
            "MPLBACKEND": "Agg",
        }
        params = StdioServerParameters(
            command=os.path.abspath(sys.executable),
            args=[str(wrapper), spec.command[0], *spec.command[1:]],
            env=environment,
            cwd=directory,
        )
        async with asyncio.timeout(spec.timeout_seconds), stdio_client(params, errlog=log) as (reader, writer):
            async with ClientSession(reader, writer) as session:
                initialized = await session.initialize()
                result = await session.call_tool(tool_name, arguments or {})
                dumped = result.model_dump(mode="json", by_alias=True, exclude_none=True)
                encoded = json.dumps(dumped, ensure_ascii=False).encode("utf-8")
                if len(encoded) > _MAX_RESPONSE_BYTES:
                    raise ValueError(f"MCP response from {spec.name}.{tool_name} exceeded {_MAX_RESPONSE_BYTES} bytes")
                return {
                    "server": spec.name,
                    "tool": tool_name,
                    "protocol_version": initialized.protocolVersion,
                    "result": dumped,
                }


def list_registered_mcp_servers() -> list[dict[str, Any]]:
    """Return public metadata for configured MCP servers."""
    return [spec.public_dict() for spec in load_mcp_registry_from_env().values()]


def call_mcp_tool(
    server_name: str,
    tool_name: str,
    arguments: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Synchronously invoke a configured stdio MCP tool inside Python execution."""
    registry = load_mcp_registry_from_env()
    spec = registry.get(server_name)
    if spec is None:
        available = ", ".join(sorted(registry)) or "none"
        raise KeyError(f"Unknown MCP server {server_name!r} (configured: {available})")
    return asyncio.run(call_registered_mcp_tool(spec, tool_name, arguments))


def describe_mcp_registry_for_prompt() -> str:
    """Summarize administrator-configured MCP servers for runtime prompts."""
    registry = load_mcp_registry_from_env()
    if not registry:
        return ""
    lines = []
    for spec in registry.values():
        tools_text = ", ".join(spec.allowed_tools) if spec.allowed_tools else "any"
        desc = f" — {spec.description}" if spec.description else ""
        lines.append(f"`{spec.name}` (tools: {tools_text}{desc})")
    return (
        "- 【已注册 MCP 工具服务】：管理员已配置外部 stdio MCP 服务："
        + "; ".join(lines)
        + "。Python 执行器中可通过 `from services.mcp_registry import call_mcp_tool, list_registered_mcp_servers` 调用，"
        "不能替代对用户本地输入文件的直接读取与验证。\n\n"
    )
