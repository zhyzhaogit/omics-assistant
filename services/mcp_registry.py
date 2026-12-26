"""Generic stdio MCP server configuration and validated registry helper."""

from __future__ import annotations

import asyncio
import atexit
import contextlib
import json
import os
import re
import shutil
import signal
import sys
import tempfile
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from concurrent.futures import Future

_SERVER_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")
_MAX_TIMEOUT_SECONDS = 300.0
_MAX_RESPONSE_BYTES = 262_144
_MAX_POOLED_SESSIONS = 8
_SESSION_IDLE_TTL_SECONDS = 300.0
_SHUTDOWN_GRACE_SECONDS = 2.0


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
            allowed_tools = tuple(dict.fromkeys(tool.strip() for tool in allowed_raw))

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


@dataclass(slots=True)
class _ToolCallRequest:
    tool_name: str
    arguments: dict[str, Any]
    future: asyncio.Future[dict[str, Any]]


@dataclass(slots=True)
class _ListToolsRequest:
    future: asyncio.Future[dict[str, Any]]


_PoolRequest = _ToolCallRequest | _ListToolsRequest


class _PooledSessionEntry:
    def __init__(self, spec: McpServerSpec, loop: asyncio.AbstractEventLoop) -> None:
        self.spec = spec
        self.directory = tempfile.mkdtemp(prefix=f"biomni-mcp-{spec.name}-")
        self.pgid_file = Path(self.directory) / "child.pgid"
        self.ready_future: asyncio.Future[str] = loop.create_future()
        self.request_queue: asyncio.Queue[_PoolRequest | None] = asyncio.Queue()
        self.last_used = time.monotonic()
        self.broken = False
        self.task: asyncio.Task[None] | None = None

    def read_pgid(self) -> int | None:
        try:
            raw = self.pgid_file.read_text(encoding="utf-8").strip()
            pgid = int(raw)
        except (OSError, ValueError):
            return None
        return pgid if pgid > 0 else None

    def is_dead(self) -> bool:
        if self.broken or self.task is None or self.task.done():
            return True
        pgid = self.read_pgid()
        if pgid is not None and pgid != os.getpgrp():
            try:
                os.killpg(pgid, 0)
            except ProcessLookupError:
                return True
            except PermissionError:
                pass
        return False


def _kill_process_group(pgid: int | None) -> None:
    if pgid is None or pgid <= 0 or pgid == os.getpgrp():
        return
    with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
        os.killpg(pgid, signal.SIGKILL)


def _drain_request_queue(queue: asyncio.Queue[_PoolRequest | None], error: BaseException) -> None:
    failure = error if isinstance(error, Exception) else RuntimeError("MCP session was terminated")
    while True:
        try:
            item = queue.get_nowait()
        except asyncio.QueueEmpty:
            break
        if item is not None and not item.future.done():
            item.future.set_exception(failure)


async def _session_runner(entry: _PooledSessionEntry) -> None:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    spec = entry.spec
    wrapper = Path(__file__).with_name("tooluniverse_provider.py")
    repo_root = str(Path(__file__).resolve().parent.parent)
    py_bin_dir = str(Path(sys.executable).resolve().parent)
    environment = {
        "PATH": f"{py_bin_dir}:/usr/local/bin:/usr/bin:/bin",
        "PYTHONPATH": os.environ.get("PYTHONPATH") or repo_root,
        "HOME": entry.directory,
        "TMPDIR": entry.directory,
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "MPLBACKEND": "Agg",
    }
    params = StdioServerParameters(
        command=os.path.abspath(sys.executable),
        args=[str(wrapper), "--pgid-file", str(entry.pgid_file), spec.command[0], *spec.command[1:]],
        env=environment,
        cwd=entry.directory,
    )
    failure: BaseException = RuntimeError("MCP session closed before initialization")
    try:
        with open(os.devnull, "w", encoding="utf-8") as log:
            async with stdio_client(params, errlog=log) as (reader, writer):
                async with ClientSession(reader, writer) as session:
                    initialized = await session.initialize()
                    protocol_version = initialized.protocolVersion
                    if not entry.ready_future.done():
                        entry.ready_future.set_result(protocol_version)
                    while True:
                        req = await entry.request_queue.get()
                        if req is None:
                            break
                        if req.future.done():
                            continue
                        if isinstance(req, _ListToolsRequest):
                            try:
                                listed = await session.list_tools()
                                dumped = listed.model_dump(mode="json", by_alias=True, exclude_none=True)
                            except asyncio.CancelledError:
                                entry.broken = True
                                raise
                            except Exception as exc:
                                entry.broken = True
                                if not req.future.done():
                                    req.future.set_exception(exc)
                                failure = exc
                                break
                            else:
                                if not req.future.done():
                                    req.future.set_result({"protocol_version": protocol_version, "tools": dumped})
                            continue
                        try:
                            result = await session.call_tool(req.tool_name, req.arguments)
                            dumped = result.model_dump(mode="json", by_alias=True, exclude_none=True)
                        except asyncio.CancelledError:
                            entry.broken = True
                            raise
                        except Exception as exc:
                            entry.broken = True
                            if not req.future.done():
                                req.future.set_exception(exc)
                            failure = exc
                            break
                        else:
                            if not req.future.done():
                                req.future.set_result({"protocol_version": protocol_version, "result": dumped})
    except BaseException as exc:
        entry.broken = True
        failure = exc
        if not entry.ready_future.done():
            entry.ready_future.set_exception(exc)
    finally:
        entry.broken = True
        if not entry.ready_future.done():
            entry.ready_future.set_exception(failure)
        _drain_request_queue(entry.request_queue, failure)


async def _teardown_entry(entry: _PooledSessionEntry, *, kill_pgid: bool = False) -> None:
    entry.broken = True
    pgid = entry.read_pgid()
    if kill_pgid:
        _kill_process_group(pgid)
        if entry.task is not None and not entry.task.done():
            entry.task.cancel()
    else:
        entry.request_queue.put_nowait(None)
    if entry.task is not None:
        with contextlib.suppress(asyncio.CancelledError, TimeoutError, Exception):
            await asyncio.wait_for(asyncio.shield(entry.task), timeout=_SHUTDOWN_GRACE_SECONDS)
    if kill_pgid or (entry.task is not None and not entry.task.done()):
        _kill_process_group(entry.read_pgid() or pgid)
        if entry.task is not None and not entry.task.done():
            entry.task.cancel()
            with contextlib.suppress(asyncio.CancelledError, TimeoutError, Exception):
                await asyncio.wait_for(asyncio.shield(entry.task), timeout=1.0)
    shutil.rmtree(entry.directory, ignore_errors=True)


class _McpSessionPool:
    """Thread-safe pool of persistent stdio MCP sessions on a dedicated event loop."""

    def __init__(
        self,
        *,
        max_sessions: int = _MAX_POOLED_SESSIONS,
        idle_ttl_seconds: float = _SESSION_IDLE_TTL_SECONDS,
    ) -> None:
        self._max_sessions = max(1, int(max_sessions))
        self._idle_ttl_seconds = max(0.0, float(idle_ttl_seconds))
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._entries: OrderedDict[McpServerSpec, _PooledSessionEntry] = OrderedDict()

    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if self._loop is not None and not self._loop.is_closed() and self._thread is not None:
                return self._loop
            ready = threading.Event()
            created: list[asyncio.AbstractEventLoop] = []

            def run_loop() -> None:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                created.append(loop)
                ready.set()
                try:
                    loop.run_forever()
                finally:
                    loop.close()

            thread = threading.Thread(target=run_loop, name="biomni-mcp-pool", daemon=True)
            thread.start()
            ready.wait()
            self._loop = created[0]
            self._thread = thread
            return self._loop

    def _submit_call(
        self,
        spec: McpServerSpec,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
    ) -> Future[dict[str, Any]]:
        if not spec.allows_tool(tool_name):
            raise PermissionError(f"Tool {tool_name!r} is not allowed for MCP server {spec.name!r}")
        loop = self._ensure_loop()
        return asyncio.run_coroutine_threadsafe(self._execute_call(spec, tool_name, arguments or {}), loop)

    def call_sync(
        self,
        spec: McpServerSpec,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return self._submit_call(spec, tool_name, arguments).result()

    async def call_async(
        self,
        spec: McpServerSpec,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return await asyncio.wrap_future(self._submit_call(spec, tool_name, arguments))

    def _submit_list_tools(self, spec: McpServerSpec) -> Future[dict[str, Any]]:
        loop = self._ensure_loop()
        return asyncio.run_coroutine_threadsafe(self._execute_list_tools(spec), loop)

    def list_tools_sync(self, spec: McpServerSpec) -> dict[str, Any]:
        return self._submit_list_tools(spec).result()

    async def list_tools_async(self, spec: McpServerSpec) -> dict[str, Any]:
        return await asyncio.wrap_future(self._submit_list_tools(spec))

    async def _evict_expired_and_dead(self) -> None:
        now = time.monotonic()
        stale: list[_PooledSessionEntry] = []
        for spec, entry in list(self._entries.items()):
            if entry.is_dead() or (now - entry.last_used) > self._idle_ttl_seconds:
                self._entries.pop(spec, None)
                stale.append(entry)
        for entry in stale:
            await _teardown_entry(entry, kill_pgid=entry.is_dead())

    async def _discard_entry(self, spec: McpServerSpec, entry: _PooledSessionEntry) -> None:
        if self._entries.get(spec) is entry:
            self._entries.pop(spec, None)
        await _teardown_entry(entry, kill_pgid=True)

    async def _execute_call(
        self,
        spec: McpServerSpec,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        loop = asyncio.get_running_loop()
        await self._evict_expired_and_dead()
        entry = self._entries.get(spec)
        if entry is None:
            while len(self._entries) >= self._max_sessions:
                _, evicted = self._entries.popitem(last=False)
                await _teardown_entry(evicted, kill_pgid=False)
            entry = _PooledSessionEntry(spec, loop)
            entry.task = loop.create_task(_session_runner(entry))
            self._entries[spec] = entry
        else:
            self._entries.move_to_end(spec)

        try:
            async with asyncio.timeout(spec.timeout_seconds):
                await asyncio.shield(entry.ready_future)
                req_future: asyncio.Future[dict[str, Any]] = loop.create_future()
                entry.request_queue.put_nowait(_ToolCallRequest(tool_name, arguments, req_future))
                payload = await req_future
            dumped = payload["result"]
            encoded = json.dumps(dumped, ensure_ascii=False).encode("utf-8")
            if len(encoded) > _MAX_RESPONSE_BYTES:
                raise ValueError(f"MCP response from {spec.name}.{tool_name} exceeded {_MAX_RESPONSE_BYTES} bytes")
        except BaseException:
            await self._discard_entry(spec, entry)
            raise

        entry.last_used = time.monotonic()
        if self._entries.get(spec) is entry:
            self._entries.move_to_end(spec)
        return {
            "server": spec.name,
            "tool": tool_name,
            "protocol_version": payload["protocol_version"],
            "result": dumped,
        }

    async def _execute_list_tools(self, spec: McpServerSpec) -> dict[str, Any]:
        loop = asyncio.get_running_loop()
        await self._evict_expired_and_dead()
        entry = self._entries.get(spec)
        if entry is None:
            while len(self._entries) >= self._max_sessions:
                _, evicted = self._entries.popitem(last=False)
                await _teardown_entry(evicted, kill_pgid=False)
            entry = _PooledSessionEntry(spec, loop)
            entry.task = loop.create_task(_session_runner(entry))
            self._entries[spec] = entry
        else:
            self._entries.move_to_end(spec)

        try:
            async with asyncio.timeout(spec.timeout_seconds):
                await asyncio.shield(entry.ready_future)
                req_future: asyncio.Future[dict[str, Any]] = loop.create_future()
                entry.request_queue.put_nowait(_ListToolsRequest(req_future))
                payload = await req_future
            dumped = payload["tools"]
            encoded = json.dumps(dumped, ensure_ascii=False).encode("utf-8")
            if len(encoded) > _MAX_RESPONSE_BYTES:
                raise ValueError(f"MCP tool list from {spec.name} exceeded {_MAX_RESPONSE_BYTES} bytes")
            raw_tools = dumped.get("tools") if isinstance(dumped, dict) else []
            tools = [
                tool
                for tool in (raw_tools or [])
                if isinstance(tool, dict) and isinstance(tool.get("name"), str) and spec.allows_tool(tool["name"])
            ]
        except BaseException:
            await self._discard_entry(spec, entry)
            raise

        entry.last_used = time.monotonic()
        if self._entries.get(spec) is entry:
            self._entries.move_to_end(spec)
        return {
            "server": spec.name,
            "protocol_version": payload["protocol_version"],
            "tools": tools,
        }

    async def _close_all_async(self) -> None:
        entries = list(self._entries.values())
        self._entries.clear()
        for entry in entries:
            await _teardown_entry(entry, kill_pgid=False)

    def close_all(self) -> None:
        with self._lock:
            loop = self._loop
            thread = self._thread
            self._loop = None
            self._thread = None
        if loop is None or loop.is_closed():
            return
        with contextlib.suppress(Exception):
            asyncio.run_coroutine_threadsafe(self._close_all_async(), loop).result(timeout=5.0)
        with contextlib.suppress(RuntimeError):
            loop.call_soon_threadsafe(loop.stop)
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)


_SESSION_POOL = _McpSessionPool()
atexit.register(_SESSION_POOL.close_all)


async def call_registered_mcp_tool(
    spec: McpServerSpec,
    tool_name: str,
    arguments: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Invoke a whitelisted tool on a configured stdio MCP server safely."""
    return await _SESSION_POOL.call_async(spec, tool_name, arguments)


async def list_registered_mcp_tools(spec: McpServerSpec) -> dict[str, Any]:
    """List whitelisted tool schemas exposed by a configured stdio MCP server."""
    return await _SESSION_POOL.list_tools_async(spec)


def list_registered_mcp_tools_sync(spec: McpServerSpec) -> dict[str, Any]:
    """Synchronously list whitelisted tool schemas exposed by a configured stdio MCP server."""
    return _SESSION_POOL.list_tools_sync(spec)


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
    return _SESSION_POOL.call_sync(spec, tool_name, arguments)


def describe_mcp_registry_for_prompt() -> str:
    """Summarize administrator-configured MCP servers for runtime prompts."""
    registry = load_mcp_registry_from_env()
    if not registry:
        return ""
    lines = []
    for spec in registry.values():
        tools_text = "any" if spec.allowed_tools is None else ", ".join(spec.allowed_tools) or "none"
        desc = f" — {spec.description}" if spec.description else ""
        lines.append(f"`{spec.name}` (tools: {tools_text}{desc})")
    return (
        "- 【已注册 MCP 工具服务】：管理员已配置外部 stdio MCP 服务："
        + "; ".join(lines)
        + "。Python 执行器中可通过 `from services.mcp_registry import call_mcp_tool, list_registered_mcp_servers` 调用，"
        "不能替代对用户本地输入文件的直接读取与验证。\n\n"
    )
