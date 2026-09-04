from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Iterator
from typing import Any
from urllib import request as urllib_request

from biomni.agent.events import AgentEvent, error_event
from biomni.agent.runtime_adapter import sanitize_error_message

Transport = Callable[..., Any]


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


class BiomniRuntimeClient:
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

    def create_session(self, *, workspace_path: str | None = None, session_id: str | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        if session_id is not None:
            payload["session_id"] = session_id
        if workspace_path is not None:
            payload["workspace_path"] = workspace_path
        return self._transport("POST", f"{self.base_url}/sessions", json=payload, stream=False)

    def stream_message(
        self,
        session_id: str,
        message: str,
        *,
        files: list[str] | None = None,
        history: list[dict[str, str]] | None = None,
    ) -> Iterator[AgentEvent]:
        try:
            payload: dict[str, Any] = {"message": message, "files": files or []}
            if history is not None:
                payload["history"] = history
            raw = self._transport(
                "POST",
                f"{self.base_url}/sessions/{session_id}/messages/stream",
                json=payload,
                stream=True,
            )
            if isinstance(raw, str):
                yield from parse_sse_events(raw)
            else:
                yield from iter_sse_events(raw)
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
                sanitize_error_message(str(exc)) or "Biomni runtime is unavailable.",
                session_id=session_id,
                details={"retryable": True},
            )

    def _default_transport(self, method: str, url: str, *, json: dict[str, Any] | None = None, stream: bool = False) -> Any:
        body = None
        headers = {"Content-Type": "application/json"}
        if json is not None:
            body = __import__("json").dumps(json).encode("utf-8")
        req = urllib_request.Request(url, data=body, headers=headers, method=method)
        if stream:
            def chunks() -> Iterator[str]:
                with urllib_request.urlopen(req, timeout=self._stream_timeout_seconds) as response:  # nosec: internal/runtime URL configured by deployer
                    while True:
                        line = response.readline()
                        if not line:
                            break
                        yield line.decode("utf-8")

            return chunks()
        with urllib_request.urlopen(req, timeout=self._request_timeout_seconds) as response:  # nosec: internal/runtime URL configured by deployer
            text = response.read().decode("utf-8")
            return __import__("json").loads(text)
