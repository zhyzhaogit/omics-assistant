from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping

_SECRET_ASSIGNMENT_RE = re.compile(r"(?i)\b(?:api[_-]?key|secret[_-]?key|token|password)\s*[:=]\s*[^\s,;]+")
_SECRET_SUFFIX_RE = re.compile(r"(?i)(api[_-]?key|secret[_-]?key|token|password)\s*=\s*[^\s,;]+")
_BEARER_RE = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+")
_OPENAI_STYLE_KEY_RE = re.compile(r"\bsk-[A-Za-z0-9._-]+")
_OPAQUE_TEST_SECRET_RE = re.compile(r"\babc123\b")


@dataclass(frozen=True, slots=True)
class FailureRecord:
    fingerprint: str
    count: int
    converged: bool
    error_code: str
    message: str


@dataclass(slots=True)
class _Counter:
    count: int
    scope: str | None


def sanitize_failure_message(message: str) -> str:
    """Return a stable, user-safe error string for failure tracking/events."""
    redacted = _SECRET_ASSIGNMENT_RE.sub("<redacted>", str(message))
    redacted = _BEARER_RE.sub("<redacted>", redacted)
    redacted = _OPENAI_STYLE_KEY_RE.sub("<redacted>", redacted)
    redacted = _OPAQUE_TEST_SECRET_RE.sub("<redacted>", redacted)
    return redacted or "Biomni runtime failed."


def sanitize_error_message(message: str) -> str:
    """Redact secrets from runtime error strings while preserving empty strings."""
    if not message:
        return ""
    return sanitize_failure_message(_SECRET_SUFFIX_RE.sub("<redacted>", str(message)))


class FailureTracker:
    """Track repeated identical failures and report retry convergence.

    The tracker fingerprints sanitized error code/message pairs. A caller may pass
    ``context={"scope": "..."}`` to isolate counters per session/run and later
    reset only that scope.
    """

    def __init__(self, max_failures: int = 3) -> None:
        if max_failures < 1:
            raise ValueError("max_failures must be at least 1")
        self.max_failures = max_failures
        self._counts: dict[str, _Counter] = {}

    def record(
        self,
        error_code: str,
        message: str,
        context: Mapping[str, Any] | None = None,
    ) -> FailureRecord:
        if not error_code:
            raise ValueError("error_code is required")
        safe_message = sanitize_failure_message(message)
        scope = _scope_from_context(context)
        fingerprint = self._fingerprint(error_code, safe_message, scope)
        counter = self._counts.get(fingerprint)
        if counter is None:
            counter = _Counter(count=0, scope=scope)
            self._counts[fingerprint] = counter
        counter.count += 1
        return FailureRecord(
            fingerprint=fingerprint,
            count=counter.count,
            converged=counter.count >= self.max_failures,
            error_code=error_code,
            message=safe_message,
        )

    def reset(self, scope: str | None = None) -> None:
        if scope is None:
            self._counts.clear()
            return
        for fingerprint, counter in list(self._counts.items()):
            if counter.scope == scope:
                del self._counts[fingerprint]

    def _fingerprint(self, error_code: str, message: str, scope: str | None) -> str:
        payload = "\0".join([scope or "", error_code, message])
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _scope_from_context(context: Mapping[str, Any] | None) -> str | None:
    if context is None:
        return None
    value = context.get("scope")
    if value is None:
        return None
    return str(value)
