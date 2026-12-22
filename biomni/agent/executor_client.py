from __future__ import annotations

import inspect
import json as json_module
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib import request as urllib_request
from urllib.parse import quote, urlencode

Transport = Callable[..., Any]
StreamTransport = Callable[..., Any]


def _optional_bool(data: dict[str, Any], field: str) -> bool:
    if field not in data:
        return False
    value = data[field]
    if type(value) is not bool:
        raise ValueError(f"Invalid {field} in executor response")
    return value


def _cancel_receipt(data: Any, run_id: str) -> dict[str, bool]:
    if not isinstance(data, dict) or data.get("run_id") != run_id:
        raise ValueError("Executor cancellation receipt identity does not match")
    accepted = _optional_bool(data, "accepted")
    terminated = _optional_bool(data, "terminated")
    namespace_reset = _optional_bool(data, "namespace_reset")
    if "accepted" not in data or "terminated" not in data:
        raise ValueError("Executor cancellation receipt is incomplete")
    if terminated and not accepted:
        raise ValueError("Executor cancellation receipt is contradictory")
    if "cancelled" in data:
        cancelled = _optional_bool(data, "cancelled")
        if cancelled != terminated:
            raise ValueError("Executor cancellation receipt has inconsistent status")
    return {
        "accepted": accepted,
        "terminated": terminated,
        "namespace_reset": namespace_reset,
    }


@dataclass(frozen=True, slots=True)
class ExecutionResult:
    language: str
    stdout: str
    stderr: str
    exit_code: int
    timed_out: bool = False
    stdout_truncated: bool = False
    stderr_truncated: bool = False
    profile_id: str | None = None
    cancelled: bool = False
    namespace_reset: bool = False
    reset_reason: str | None = None


@dataclass(frozen=True, slots=True)
class ExecutionStreamEvent:
    type: str
    content: str | None = None
    metadata: dict[str, Any] | None = None


class ExecutorClient:
    def __init__(
        self,
        base_url: str,
        *,
        transport: Transport | None = None,
        stream_transport: StreamTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._transport = transport or self._default_transport
        self._stream_transport = stream_transport or self._default_stream_transport

    def execute(
        self,
        *,
        language: str,
        profile_id: str | None = None,
        code: str,
        workspace_path: str,
        timeout_seconds: int,
        session_key: str | None = None,
        run_id: str | None = None,
        env_id: str | None = None,
    ) -> ExecutionResult:
        payload = {
            "language": language,
            "code": code,
            "workspace_path": workspace_path,
            "timeout_seconds": timeout_seconds,
        }
        if profile_id:
            payload["profile_id"] = profile_id
        if session_key:
            payload["session_key"] = session_key
        if run_id:
            payload["run_id"] = run_id
        if env_id:
            payload["env_id"] = env_id
        data = self._transport("POST", f"{self.base_url}/execute", json=payload)
        response_profile_id = data.get("profile_id") or profile_id
        return ExecutionResult(
            language=str(data.get("language") or language),
            profile_id=str(response_profile_id) if response_profile_id else None,
            stdout=str(data.get("stdout") or ""),
            stderr=str(data.get("stderr") or ""),
            exit_code=int(data.get("exit_code") or 0),
            timed_out=bool(data.get("timed_out")),
            stdout_truncated=bool(data.get("stdout_truncated")),
            stderr_truncated=bool(data.get("stderr_truncated")),
            cancelled=data.get("cancelled") is True,
            namespace_reset=data.get("namespace_reset") is True,
            reset_reason=str(data["reset_reason"]) if data.get("reset_reason") else None,
        )

    def stream_execute(
        self,
        *,
        language: str,
        profile_id: str | None = None,
        code: str,
        workspace_path: str,
        timeout_seconds: int,
        session_key: str | None = None,
        run_id: str | None = None,
        env_id: str | None = None,
    ):
        payload = {
            "language": language,
            "code": code,
            "workspace_path": workspace_path,
            "timeout_seconds": timeout_seconds,
        }
        if profile_id:
            payload["profile_id"] = profile_id
        if session_key:
            payload["session_key"] = session_key
        if run_id:
            payload["run_id"] = run_id
        if env_id:
            payload["env_id"] = env_id
        for event in self._stream_transport("POST", f"{self.base_url}/execute/stream", json=payload):
            if isinstance(event, ExecutionStreamEvent):
                yield event
                continue
            if not isinstance(event, dict):
                continue
            metadata = event.get("metadata")
            yield ExecutionStreamEvent(
                type=str(event.get("type") or ""),
                content=str(event["content"]) if event.get("content") is not None else None,
                metadata=dict(metadata) if isinstance(metadata, dict) else {},
            )

    def cancel_run(self, run_id: str, *, fence: bool = False) -> dict[str, bool]:
        suffix = "?fence=true" if fence else ""
        data = self._transport("POST", f"{self.base_url}/runs/{run_id}/cancel{suffix}", json={})
        return _cancel_receipt(data, run_id)

    def list_environments(self) -> dict[str, Any]:
        return self._transport("GET", f"{self.base_url}/environments")

    def list_profiles(self) -> dict[str, Any]:
        return self._transport("GET", f"{self.base_url}/profiles")

    def list_project_packages(self, env_id: str) -> dict[str, Any]:
        encoded_env_id = quote(env_id, safe="")
        return self._transport("GET", f"{self.base_url}/envs/{encoded_env_id}/packages")

    def install_project_packages(
        self,
        env_id: str,
        *,
        ecosystem: str,
        packages: list[str],
        source: str | None = None,
        timeout_seconds: int = 300,
    ) -> dict[str, Any]:
        encoded_env_id = quote(env_id, safe="")
        payload: dict[str, Any] = {
            "ecosystem": ecosystem,
            "packages": list(packages),
            "timeout_seconds": int(timeout_seconds),
        }
        if source is not None:
            payload["source"] = source
        return self._call_transport(
            "POST",
            f"{self.base_url}/envs/{encoded_env_id}/packages",
            json=payload,
            timeout=int(timeout_seconds) + 30,
        )

    def reset_project_packages(self, env_id: str, *, ecosystem: str = "all") -> dict[str, Any]:
        encoded_env_id = quote(env_id, safe="")
        query = urlencode({"ecosystem": ecosystem})
        return self._transport("DELETE", f"{self.base_url}/envs/{encoded_env_id}/packages?{query}")

    def get_metrics(self) -> dict[str, Any]:
        data = self._call_transport("GET", f"{self.base_url}/metrics", timeout=5)
        return dict(data) if isinstance(data, dict) else {}

    def _call_transport(
        self,
        method: str,
        url: str,
        *,
        json: dict[str, Any] | None = None,
        timeout: int | None = None,
    ) -> Any:
        if timeout is not None and self._transport_accepts_timeout():
            return self._transport(method, url, json=json, timeout=timeout)
        return self._transport(method, url, json=json)

    def _transport_accepts_timeout(self) -> bool:
        try:
            params = inspect.signature(self._transport).parameters
        except (TypeError, ValueError):
            return False
        return "timeout" in params or any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())

    def _default_transport(
        self,
        method: str,
        url: str,
        *,
        json: dict[str, Any] | None = None,
        timeout: int | None = None,
    ) -> Any:
        body = None
        headers = {"Content-Type": "application/json"}
        effective_timeout = int(timeout) if timeout is not None else 60
        if json is not None:
            if timeout is None and json.get("timeout_seconds") is not None:
                effective_timeout = int(json["timeout_seconds"]) + 10
            body = json_module.dumps(json).encode("utf-8")
        req = urllib_request.Request(url, data=body, headers=headers, method=method)
        with urllib_request.urlopen(req, timeout=effective_timeout) as response:  # nosec: internal executor URL configured by deployer
            return json_module.loads(response.read().decode("utf-8"))

    def stream_install_project_packages(
        self,
        env_id: str,
        *,
        ecosystem: str,
        packages: list[str],
        source: str | None = None,
        timeout_seconds: int = 300,
    ):
        encoded_env_id = quote(env_id, safe="")
        payload: dict[str, Any] = {
            "ecosystem": ecosystem,
            "packages": list(packages),
            "timeout_seconds": int(timeout_seconds),
        }
        if source is not None:
            payload["source"] = source
        for event in self._call_stream_transport(
            "POST",
            f"{self.base_url}/envs/{encoded_env_id}/packages/stream",
            json=payload,
            timeout=int(timeout_seconds) + 30,
        ):
            if isinstance(event, ExecutionStreamEvent):
                yield event
                continue
            if not isinstance(event, dict):
                continue
            metadata = event.get("metadata")
            yield ExecutionStreamEvent(
                type=str(event.get("type") or ""),
                content=str(event["content"]) if event.get("content") is not None else None,
                metadata=dict(metadata) if isinstance(metadata, dict) else {},
            )

    def _call_stream_transport(
        self,
        method: str,
        url: str,
        *,
        json: dict[str, Any] | None = None,
        timeout: int | None = None,
    ):
        if timeout is not None and self._stream_transport_accepts_timeout():
            return self._stream_transport(method, url, json=json, timeout=timeout)
        return self._stream_transport(method, url, json=json)

    def _stream_transport_accepts_timeout(self) -> bool:
        try:
            params = inspect.signature(self._stream_transport).parameters
        except (TypeError, ValueError):
            return False
        return "timeout" in params or any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())

    def _default_stream_transport(
        self,
        method: str,
        url: str,
        *,
        json: dict[str, Any] | None = None,
        timeout: int | None = None,
    ):
        body = None
        headers = {"Content-Type": "application/json", "Accept": "text/event-stream"}
        effective_timeout = int(timeout) if timeout is not None else 60
        if json is not None:
            if timeout is None:
                effective_timeout = int(json.get("timeout_seconds") or 60) + 10
            body = json_module.dumps(json).encode("utf-8")
        req = urllib_request.Request(url, data=body, headers=headers, method=method)
        with urllib_request.urlopen(req, timeout=effective_timeout) as response:  # nosec: internal executor URL configured by deployer
            buffer = ""
            for raw_line in response:
                buffer += raw_line.decode("utf-8")
                while "\n\n" in buffer:
                    block, buffer = buffer.split("\n\n", 1)
                    event = _parse_sse_block(block)
                    if event is not None:
                        yield event
            event = _parse_sse_block(buffer)
            if event is not None:
                yield event


def _parse_sse_block(block: str) -> dict[str, Any] | None:
    event_type: str | None = None
    data_lines: list[str] = []
    for line in block.splitlines():
        if line.startswith("event:"):
            event_type = line.removeprefix("event:").strip()
        elif line.startswith("data:"):
            data_lines.append(line.removeprefix("data:").lstrip())
    if not event_type and not data_lines:
        return None
    try:
        payload = json_module.loads("\n".join(data_lines) or "{}")
    except json_module.JSONDecodeError:
        payload = {"type": "malformed_sse_json", "content": "\n".join(data_lines), "metadata": {}}
    if event_type:
        payload.setdefault("type", event_type)
    return payload
