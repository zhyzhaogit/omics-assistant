from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Iterable, Iterator
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from typing import Any
from urllib import request as urllib_request
from urllib.error import HTTPError

import httpx

from omics_assistant.agent.events import AgentEvent, error_event
from omics_assistant.agent.failure_tracker import sanitize_error_message

Transport = Callable[..., Any]


def _cancel_receipt(data: Any, session_id: str, run_id: str) -> dict[str, bool]:
    if not isinstance(data, dict) or data.get("session_id") != session_id or data.get("run_id") != run_id:
        raise ValueError("Runtime cancellation receipt identity does not match")
    values: dict[str, bool] = {}
    for field in ("accepted", "terminated"):
        value = data.get(field)
        if type(value) is not bool:
            raise ValueError(f"Invalid {field} in runtime cancellation receipt")
        values[field] = value
    namespace_reset = data.get("namespace_reset", False)
    if type(namespace_reset) is not bool:
        raise ValueError("Invalid namespace_reset in runtime cancellation receipt")
    if values["terminated"] and not values["accepted"]:
        raise ValueError("Runtime cancellation receipt is contradictory")
    return {**values, "namespace_reset": namespace_reset}


class _CancellableResponseChunks:
    """Keep HTTP I/O and cleanup on the pump thread, including the wait for headers."""

    def __init__(self, request: httpx.Request, timeout_seconds: int) -> None:
        self._request = request
        self._timeout_seconds = timeout_seconds
        self._cancelled = threading.Event()
        self._read_task: asyncio.Task | None = None

    async def _lines(self) -> AsyncGenerator[str, None]:
        async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
            response = await client.send(self._request, stream=True)
            try:
                if not response.is_success:
                    raise OSError(f"HTTP Error {response.status_code}: {response.reason_phrase}")
                async for line in response.aiter_lines():
                    yield line + "\n"
            finally:
                await response.aclose()

    async def _read(self, lines: AsyncIterator[str]) -> str:
        self._read_task = asyncio.current_task()
        try:
            if self._cancelled.is_set():
                raise asyncio.CancelledError
            return await anext(lines)
        finally:
            self._read_task = None

    def __iter__(self) -> Iterator[str]:
        with asyncio.Runner(loop_factory=asyncio.new_event_loop) as runner:
            lines = self._lines()
            try:
                while True:
                    yield runner.run(self._read(lines))
            except StopAsyncIteration:
                return
            except httpx.TimeoutException as exc:
                raise TimeoutError("Runtime stream timed out.") from exc
            finally:
                runner.run(lines.aclose())

    def cancel(self) -> None:
        if self._cancelled.is_set():
            return
        self._cancelled.set()
        task = self._read_task
        if task is not None:
            with suppress(RuntimeError):  # The reader may already have closed its loop.
                task.get_loop().call_soon_threadsafe(task.cancel)


def _cancel_transport(stream: Any) -> bool:
    cancel = getattr(stream, "cancel", None)
    if not callable(cancel):
        return False
    try:
        cancel()
    except (OSError, RuntimeError, ValueError):
        return False
    return True


class RuntimeStreamControl:
    """Bind one pump to its active read across message retries and checkpoint resumes."""

    def __init__(self, session_id: str, run_id: str) -> None:
        self.key = (session_id, run_id)
        self.stopped = threading.Event()
        self.transport: Any = None

    @contextmanager
    def bind(self) -> Iterator[None]:
        token = _pump_control.set(self)
        try:
            yield
        finally:
            _pump_control.reset(token)

    def stop(self) -> None:
        self.stopped.set()
        _cancel_transport(self.transport)


_pump_control: ContextVar[RuntimeStreamControl | None] = ContextVar("runtime_pump_control", default=None)


def parse_sse_events(raw: str) -> list[AgentEvent]:
    return list(iter_sse_events([raw]))


def iter_sse_events(chunks: Iterable[str | bytes]) -> Iterator[AgentEvent]:
    buffer = ""
    for chunk in chunks:
        buffer += chunk.decode("utf-8") if isinstance(chunk, bytes) else str(chunk)
        while "\n\n" in buffer:
            block, buffer = buffer.split("\n\n", 1)
            event = _parse_sse_block(block)
            if event is not None:
                yield event
    tail = buffer.strip()
    if tail:
        event = _parse_sse_block(tail)
        if event is not None:
            yield event


def _parse_sse_block(block: str) -> AgentEvent | None:
    block = block.strip()
    if not block or block.startswith(":"):
        return None
    data_lines = []
    for line in block.splitlines():
        if line.startswith("data:"):
            data_lines.append(line[len("data:") :].strip())
    if not data_lines:
        return None
    try:
        payload = json.loads("\n".join(data_lines))
    except json.JSONDecodeError as exc:
        raise ValueError("Invalid SSE JSON payload") from exc
    return AgentEvent(
        type=payload["type"],
        session_id=payload.get("session_id"),
        run_id=payload.get("run_id"),
        content=payload.get("content"),
        metadata=payload.get("metadata") or {},
        timestamp=payload.get("timestamp") or AgentEvent(type=payload["type"]).timestamp,
    )


class AgentRuntimeClient:
    def __init__(
        self,
        base_url: str,
        *,
        transport: Transport | None = None,
        request_timeout_seconds: int = 60,
        stream_timeout_seconds: int = 600,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._transport = transport or self._default_transport
        self._request_timeout_seconds = request_timeout_seconds
        self._stream_timeout_seconds = stream_timeout_seconds
        self._active_streams: dict[tuple[str, str | None], Any] = {}
        self._active_streams_lock = threading.Lock()

    def create_session(self, *, workspace_path: str | None = None, session_id: str | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        if session_id is not None:
            payload["session_id"] = session_id
        if workspace_path is not None:
            payload["workspace_path"] = workspace_path
        return self._transport("POST", f"{self.base_url}/sessions", json=payload, stream=False)

    def delete_session(self, session_id: str) -> bool:
        try:
            self._transport("DELETE", f"{self.base_url}/sessions/{session_id}", json=None, stream=False)
            return True
        except HTTPError as exc:
            return exc.code == 404
        except Exception:
            return False

    def generate_title(self, message: str) -> str | None:
        trimmed = message.strip()
        if not trimmed:
            return None
        try:
            data = self._transport(
                "POST",
                f"{self.base_url}/title",
                json={"message": trimmed[:800]},
                stream=False,
            )
        except Exception:
            return None
        if not isinstance(data, dict):
            return None
        title = data.get("title")
        if isinstance(title, str) and title.strip():
            return title.strip()
        return None

    def stream_message(
        self,
        session_id: str,
        message: str,
        *,
        files: list[str] | None = None,
        history: list[dict[str, str]] | None = None,
        run_id: str | None = None,
        task_context: dict[str, Any] | None = None,
        execution_mode: str | None = None,
    ) -> Iterator[AgentEvent]:
        try:
            payload: dict[str, Any] = {"message": message, "files": files or []}
            if history is not None:
                payload["history"] = history
            if run_id is not None:
                payload["run_id"] = run_id
            if task_context is not None:
                payload["task_context"] = task_context
            if execution_mode is not None:
                payload["execution_mode"] = execution_mode
            raw = self._transport(
                "POST",
                f"{self.base_url}/sessions/{session_id}/messages/stream",
                json=payload,
                stream=True,
            )
            yield from self._stream_events(raw, session_id, run_id)
        except ValueError as exc:
            yield error_event(
                "protocol_error",
                sanitize_error_message(str(exc)) or "Invalid runtime protocol response.",
                session_id=session_id,
                details={"retryable": False},
            )
        except Exception as exc:  # pragma: no cover - exercised by behavior tests
            yield error_event(
                "runtime_unavailable",
                sanitize_error_message(str(exc)) or "Agent runtime is unavailable.",
                session_id=session_id,
                details={"retryable": True},
            )

    def _stream_events(self, raw: Any, session_id: str, run_id: str | None) -> Iterator[AgentEvent]:
        if isinstance(raw, str):
            yield from parse_sse_events(raw)
            return
        key = (session_id, run_id)
        control = _pump_control.get()
        if control is not None and control.key != key:
            control = None
        with self._active_streams_lock:
            self._active_streams[key] = raw
        try:
            if control is not None:
                control.transport = raw
                if control.stopped.is_set():
                    return
            yield from iter_sse_events(raw)
        except asyncio.CancelledError:
            # Let cancellation bypass the SSE parser's final, possibly partial, block.
            if not isinstance(raw, _CancellableResponseChunks):
                raise
        finally:
            if control is not None:
                control.transport = None
            with self._active_streams_lock:
                if self._active_streams.get(key) is raw:
                    self._active_streams.pop(key)
            if hasattr(raw, "close"):
                with suppress(RuntimeError, ValueError):
                    raw.close()

    def cancel_stream(self, session_id: str, run_id: str | None = None) -> bool:
        """Interrupt only this local read. Execution termination requires a runtime receipt."""
        with self._active_streams_lock:
            stream = self._active_streams.get((session_id, run_id))
        return _cancel_transport(stream)

    def decide_plan_approval(
        self,
        session_id: str,
        run_id: str,
        approval_id: str,
        action: str,
        *,
        feedback: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "approval_id": approval_id,
            "action": action,
        }
        if feedback is not None:
            payload["feedback"] = feedback
        data = self._transport(
            "POST",
            f"{self.base_url}/sessions/{session_id}/runs/{run_id}/plan-approval",
            json=payload,
            stream=False,
        )
        identity = {"session_id": session_id, "run_id": run_id, "approval_id": approval_id, "action": action}
        if not isinstance(data, dict) or any(data.get(key) != value for key, value in identity.items()):
            raise ValueError("Runtime plan decision receipt identity does not match")
        return data

    def resume_run(
        self,
        session_id: str,
        run_id: str,
        *,
        approval_id: str,
        action: str,
        feedback: str | None = None,
        checkpoint: dict[str, Any] | None = None,
    ) -> Iterator[AgentEvent]:
        try:
            payload: dict[str, Any] = {
                "approval_id": approval_id,
                "action": action,
                "checkpoint": dict(checkpoint or {}),
            }
            if feedback is not None:
                payload["feedback"] = feedback
            raw = self._transport(
                "POST",
                f"{self.base_url}/sessions/{session_id}/runs/{run_id}/resume",
                json=payload,
                stream=True,
            )
            yield from self._stream_events(raw, session_id, run_id)
        except ValueError as exc:
            yield error_event(
                "protocol_error",
                sanitize_error_message(str(exc)) or "Invalid runtime protocol response.",
                session_id=session_id,
                run_id=run_id,
                details={"retryable": False},
            )
        except Exception as exc:  # pragma: no cover - exercised by behavior tests
            yield error_event(
                "runtime_unavailable",
                sanitize_error_message(str(exc)) or "Agent runtime is unavailable.",
                session_id=session_id,
                run_id=run_id,
                details={"retryable": True},
            )

    def cancel_run(self, session_id: str, run_id: str, *, fence: bool = False) -> dict[str, bool]:
        suffix = "?fence=true" if fence else ""
        data = self._transport(
            "POST",
            f"{self.base_url}/sessions/{session_id}/runs/{run_id}/cancel{suffix}",
            json={},
            stream=False,
        )
        ack = _cancel_receipt(data, session_id, run_id)
        if ack["terminated"]:
            self.cancel_stream(session_id, run_id)
        return ack

    def _default_transport(
        self, method: str, url: str, *, json: dict[str, Any] | None = None, stream: bool = False
    ) -> Any:
        if stream:
            return _CancellableResponseChunks(httpx.Request(method, url, json=json), self._stream_timeout_seconds)
        body = None
        headers = {"Content-Type": "application/json"}
        if json is not None:
            body = __import__("json").dumps(json).encode("utf-8")
        req = urllib_request.Request(url, data=body, headers=headers, method=method)
        with urllib_request.urlopen(req, timeout=self._request_timeout_seconds) as response:  # nosec: internal/runtime URL configured by deployer
            text = response.read().decode("utf-8")
            if not text.strip():
                return None
            return __import__("json").loads(text)
