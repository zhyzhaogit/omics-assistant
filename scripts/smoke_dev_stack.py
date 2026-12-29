#!/usr/bin/env python3
"""End-to-end smoke test against a running Omics Assistant development stack.

Drives the exact first-contact flow a new user takes, using only the HTTP API
of the Fusion API (default http://127.0.0.1:18002) and the standard library:

    register -> default project -> session -> upload -> two chat turns ->
    artifacts -> logout -> session revoked -> re-login -> logout-all

Explicit model unavailability before an answer is a SKIP. Other errors fail
the smoke test. Use --require-chat to also fail on skips.

Usage:
    python3 scripts/smoke_dev_stack.py                # against 127.0.0.1:18002
    python3 scripts/smoke_dev_stack.py --base-url http://127.0.0.1:18002

Exit codes: 0 = no failures, 1 = failure or a skip under --require-chat, 2 = stack unreachable.
"""

from __future__ import annotations

import argparse
import json
import secrets
import sys
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from http.cookiejar import CookieJar
from typing import TYPE_CHECKING
from urllib import error as urllib_error
from urllib import request as urllib_request

if TYPE_CHECKING:
    from collections.abc import Callable

DEFAULT_BASE_URL = "http://127.0.0.1:18002"
DEFAULT_CHAT_TIMEOUT_SECONDS = 90
ASSISTANT_EVENT_TYPES = {"assistant_message", "assistant_delta", "final_answer"}


class StackUnavailable(RuntimeError):
    """The Fusion API could not be reached."""


@dataclass(slots=True)
class Step:
    name: str
    status: str  # PASS / SKIP / FAIL
    detail: str = ""


@dataclass(slots=True)
class Response:
    status: int
    body: bytes

    def json(self) -> dict:
        return json.loads(self.body.decode("utf-8"))


class FusionClient:
    """Minimal cookie-carrying Fusion API client on the standard library."""

    def __init__(self, base_url: str, chat_timeout: float = DEFAULT_CHAT_TIMEOUT_SECONDS) -> None:
        self.base_url = base_url.rstrip("/")
        self.chat_timeout = chat_timeout
        self.jar = CookieJar()
        # No proxy: the dev stack is loopback-only by design.
        self.opener = urllib_request.build_opener(
            urllib_request.ProxyHandler({}), urllib_request.HTTPCookieProcessor(self.jar)
        )

    def request(
        self,
        method: str,
        path: str,
        body: dict | bytes | None = None,
        csrf: str | None = None,
        timeout: float | None = None,
        content_type: str | None = None,
    ) -> Response:
        data = None
        if isinstance(body, bytes):
            data = body
        elif body is not None:
            data = json.dumps(body).encode("utf-8")
        req = urllib_request.Request(
            self.base_url + path,
            data=data,
            method=method,
        )
        if content_type:
            req.add_header("Content-Type", content_type)
        elif isinstance(body, bytes):
            req.add_header("Content-Type", "application/octet-stream")
        elif body is not None:
            req.add_header("Content-Type", "application/json")
        if csrf:
            req.add_header("X-CSRF-Token", csrf)
        try:
            with self.opener.open(req, timeout=timeout or self.chat_timeout) as resp:
                return Response(resp.status, resp.read())
        except urllib_error.HTTPError as exc:
            return Response(exc.code, exc.read())
        except (urllib_error.URLError, OSError) as exc:
            raise StackUnavailable(f"{method} {path} failed: {exc}") from exc

    def stream_sse(
        self,
        path: str,
        body: dict,
        csrf: str | None = None,
        *,
        on_event: Callable[[dict], None] | None = None,
    ) -> list[dict]:
        """POST and collect every SSE `data:` payload until the stream ends."""
        req = urllib_request.Request(self.base_url + path, data=json.dumps(body).encode("utf-8"), method="POST")
        req.add_header("Content-Type", "application/json")
        req.add_header("Accept", "text/event-stream")
        if csrf:
            req.add_header("X-CSRF-Token", csrf)
        events: list[dict] = []
        try:
            with self.opener.open(req, timeout=self.chat_timeout) as resp:
                if resp.status != 200:
                    raise StackUnavailable(f"stream returned HTTP {resp.status}: {resp.read()[:200]!r}")
                for raw_line in resp:
                    line = raw_line.decode("utf-8").strip()
                    if line.startswith("data:"):
                        try:
                            payload = json.loads(line[len("data:") :].strip())
                        except json.JSONDecodeError:
                            continue
                        events.append(payload)
                        if on_event is not None:
                            on_event(payload)
        except urllib_error.HTTPError as exc:
            return [{"type": "http_error", "content": f"HTTP {exc.code}: {exc.read()[:200]!r}"}]
        except (urllib_error.URLError, OSError) as exc:
            raise StackUnavailable(f"stream to {path} failed: {exc}") from exc
        return events

    def csrf_token(self) -> str:
        resp = self.request("GET", "/api/v1/auth/csrf")
        if resp.status != 200:
            raise StackUnavailable(f"/api/v1/auth/csrf returned HTTP {resp.status}")
        return resp.json()["csrf_token"]


def temporary_password() -> str:
    """Meet the registration character requirements even for an all-letter random token."""
    return "Aa1-" + secrets.token_urlsafe(24)


def _terminal_conflict(events: list[dict]) -> str | None:
    for index, event in enumerate(events):
        kind = event.get("type")
        meta = event.get("metadata", {})
        if not isinstance(meta, dict):
            return f"invalid {kind} metadata"
        if kind in {"run_cancelled", "failure_converged", "run_failed", "plan_rejected"}:
            return kind
        if kind == "trace" and meta.get("phase") == "plan_rejected_terminated":
            return meta["phase"]
        if kind != "done":
            continue
        if index != len(events) - 1:
            return "duplicate or non-terminal done"
        failure_flags = ("failed", "cancelled", "rejected", "timed_out", "interrupted", "execution_uncertain")
        failed_statuses = (*failure_flags, "error")
        exit_code = meta.get("exit_code", 0)
        if (
            type(exit_code) is not int
            or exit_code != 0
            or any(meta.get(key, False) is not False for key in failure_flags)
            or any(meta.get(key) in failed_statuses for key in ("status", "run_status", "terminal_status"))
            or event.get("status") in failed_statuses
            or meta.get("error_code")
            or meta.get("error_summary")
            or meta.get("error")
        ):
            return "done reports a failed run"
        if meta.get("unverified_run_id") or any(
            key in meta and meta[key] != event.get(key) for key in ("session_id", "run_id")
        ):
            return "inconsistent done identity"
    return None


def stream_failure(events: list[dict]) -> str | None:
    """Require one final commit and verify any executor recovery before accepting it."""
    conflict = _terminal_conflict(events)
    if conflict:
        return conflict
    done = events[-1] if events and events[-1].get("type") == "done" else {}
    run_id = done.get("run_id")
    session_id = done.get("session_id")
    seen_actions = set()
    pending_failure = None
    for event in events:
        kind = event.get("type")
        meta = event.get("metadata", {})
        rejected = kind == "error" and meta.get("error_code") == "executor_execution_rejected"
        if kind in {"error", "http_error"} and not rejected:
            return str(event.get("content") or meta or kind)[:200]
        if not rejected and kind != "execution_completed":
            continue

        # Fusion retains rejected actions for audit. Only a later, distinct action
        # with an original executor receipt can establish recovery for this run.
        action = meta.get("action_id")
        if (
            not isinstance(run_id, str)
            or not run_id.strip()
            or event.get("run_id") != run_id
            or event.get("session_id") != session_id
            or meta.get("session_id", session_id) != session_id
            or meta.get("run_id", run_id if rejected else None) != run_id
            or meta.get("unverified_run_id")
            or not isinstance(action, str)
            or not action.strip()
            or action in seen_actions
        ):
            return "unverified or duplicate executor action for this run"
        seen_actions.add(action)
        if rejected or meta.get("ok") is False:
            pending_failure = str(event.get("content") or meta.get("error_code") or "execution failed")[:200]
        elif (
            meta.get("ok") is not True
            or type(meta.get("exit_code")) is not int
            or meta["exit_code"] != 0
            or meta.get("cancelled") is not False
            or meta.get("timed_out") is not False
        ):
            return "invalid execution_completed success receipt"
        else:
            pending_failure = None
    if pending_failure:
        return pending_failure
    if not done:
        return "stream ended without done"
    if done.get("metadata", {}).get("ok") is not True:
        return "run did not complete successfully"
    return None


def _model_unavailable(event: dict) -> bool:
    if event.get("type") != "error":
        return False
    code = (event.get("metadata") or {}).get("error_code")
    if code == "runtime_error":
        # NativeAgentAdapter forwards sanitized SDK initialization errors under runtime_error.
        message = str(event.get("content") or "")
        return message.startswith(
            (
                "Missing credentials. Please pass an `api_key`",
                "The api_key client option must be set",
                '"Could not resolve authentication method. Expected one of api_key, auth_token, or credentials',
            )
        )
    if code:
        return code in {"model_unavailable", "model_not_configured"}
    return event.get("content") == "model unavailable"


def chat_step(turn: int, events: list[dict]) -> Step:
    name = f"chat turn {turn}"
    answered = any(
        event.get("type") in ASSISTANT_EVENT_TYPES and str(event.get("content") or "").strip() for event in events
    )
    failure = stream_failure(events)
    if failure:
        errors = [event for event in events if event.get("type") in {"error", "http_error"}]
        unavailable = (
            not answered
            and bool(errors)
            and not _terminal_conflict(events)
            and all(_model_unavailable(e) for e in errors)
        )
        return Step(name, "SKIP" if unavailable else "FAIL", failure)
    if not answered:
        return Step(name, "FAIL", "no assistant response")
    return Step(name, "PASS", f"{len(events)} event(s)")


def run_smoke(base_url: str = DEFAULT_BASE_URL, chat_timeout: float = DEFAULT_CHAT_TIMEOUT_SECONDS) -> list[Step]:
    steps: list[Step] = []

    client = FusionClient(base_url, chat_timeout)
    try:
        resp = client.request("GET", "/health")
    except StackUnavailable as exc:
        raise exc
    steps.append(
        Step(
            "health",
            "PASS" if resp.status == 200 and resp.json().get("status") == "ok" else "FAIL",
            f"HTTP {resp.status}",
        )
    )

    csrf = client.csrf_token()
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    username = f"smoke-{stamp}-{uuid.uuid4().hex[:4]}"
    password = temporary_password()
    resp = client.request(
        "POST",
        "/api/v1/auth/register",
        {
            "username": username,
            "password": password,
            "display_name": "Smoke Test",
        },
        csrf=csrf,
    )
    ok = resp.status == 200 and resp.json().get("authenticated") is True
    steps.append(Step("register", "PASS" if ok else "FAIL", f"HTTP {resp.status} user={username}"))
    if not ok:
        steps.append(Step("remaining steps", "FAIL", "cannot continue without a session"))
        return steps

    resp = client.request("GET", "/api/v1/capabilities")
    steps.append(Step("capabilities", "PASS" if resp.status == 200 else "FAIL", f"HTTP {resp.status}"))

    resp = client.request("GET", "/api/v1/projects")
    projects = resp.json().get("projects", []) if resp.status == 200 else []
    steps.append(
        Step(
            "default project provisioned",
            "PASS" if resp.status == 200 and len(projects) >= 1 else "FAIL",
            f"{len(projects)} project(s)",
        )
    )

    resp = client.request("POST", "/api/v1/sessions", {}, csrf=client.csrf_token())
    session_id = resp.json().get("id") if resp.status == 200 else None
    steps.append(Step("create session", "PASS" if session_id else "FAIL", f"HTTP {resp.status} id={session_id}"))
    if not session_id:
        return steps

    content = b"omics assistant smoke test file\n"
    resp = client.request(
        "POST",
        f"/api/v1/sessions/{session_id}/files/upload?filename=hello.txt",
        content,
        csrf=client.csrf_token(),
        content_type="text/plain",
    )
    upload_ok = resp.status == 201
    if upload_ok:
        listing = client.request("GET", f"/api/v1/sessions/{session_id}/files")
        upload_ok = listing.status == 200 and any(f.get("name") == "hello.txt" for f in listing.json().get("files", []))
    steps.append(Step("upload file + listing", "PASS" if upload_ok else "FAIL", f"HTTP {resp.status}"))

    chat_steps: list[Step] = []
    history_ok = True
    for turn, message in enumerate(
        [
            "Reply with exactly: SMOKE_OK",
            "What did I ask you to reply with in my previous message?",
        ],
        start=1,
    ):
        events = client.stream_sse(
            f"/api/v1/sessions/{session_id}/messages", {"message": message}, csrf=client.csrf_token()
        )
        chat_steps.append(chat_step(turn, events))

    projection = client.request("GET", f"/api/v1/sessions/{session_id}/projection")
    if projection.status == 200:
        messages = projection.json().get("messages", [])
        user_messages = [m for m in messages if m.get("role") == "user"]
        history_ok = len(user_messages) == 2 and user_messages[0].get("content") == "Reply with exactly: SMOKE_OK"
        detail = f"{len(messages)} message(s), {len(user_messages)} user message(s)"
    else:
        history_ok = False
        detail = f"projection HTTP {projection.status}"
    chat_steps.append(Step("multi-turn history preserved", "PASS" if history_ok else "FAIL", detail))
    steps.extend(chat_steps)

    resp = client.request("GET", f"/api/v1/sessions/{session_id}/artifacts")
    steps.append(Step("artifacts endpoint", "PASS" if resp.status == 200 else "FAIL", f"HTTP {resp.status}"))

    resp = client.request("POST", "/api/v1/auth/logout", {}, csrf=client.csrf_token())
    revoked = resp.status == 204
    if revoked:
        revoked = client.request("GET", "/api/v1/auth/me").status == 401
    steps.append(Step("logout revokes session", "PASS" if revoked else "FAIL", f"HTTP {resp.status}"))

    fresh = FusionClient(base_url, chat_timeout)
    csrf = fresh.csrf_token()
    resp = fresh.request("POST", "/api/v1/auth/login", {"username": username, "password": password}, csrf=csrf)
    relogin_ok = resp.status == 200 and resp.json().get("authenticated") is True
    if relogin_ok:
        fresh.request("POST", "/api/v1/auth/logout-all", {}, csrf=fresh.csrf_token())
        relogin_ok = fresh.request("GET", "/api/v1/auth/me").status == 401
    steps.append(Step("re-login + logout-all", "PASS" if relogin_ok else "FAIL", f"HTTP {resp.status}"))

    return steps


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--chat-timeout", type=float, default=DEFAULT_CHAT_TIMEOUT_SECONDS)
    parser.add_argument("--require-chat", action="store_true", help="Fail if a model-dependent step is skipped")
    args = parser.parse_args()

    try:
        steps = run_smoke(args.base_url, args.chat_timeout)
    except StackUnavailable as exc:
        print(f"stack unavailable: {exc}", file=sys.stderr)
        return 2

    width = max(len(step.name) for step in steps)
    for step in steps:
        print(f"{step.status:<4}  {step.name:<{width}}  {step.detail}")
    passed = sum(step.status == "PASS" for step in steps)
    skipped = sum(step.status == "SKIP" for step in steps)
    print(f"\n{passed}/{len(steps)} steps passed; {skipped} skipped")
    return 1 if passed + skipped < len(steps) or (args.require_chat and skipped) else 0


if __name__ == "__main__":
    sys.exit(main())
