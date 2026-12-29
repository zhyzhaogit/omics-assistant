from __future__ import annotations

from typing import Any


def _normalize_event(
    raw: Any,
    *,
    action_id: str,
    run_id: str,
    language: str,
    profile_id: str,
) -> dict[str, Any]:
    if isinstance(raw, dict):
        event_type = str(raw.get("type") or "")
        content = raw.get("content")
        raw_metadata = raw.get("metadata")
    else:
        event_type = str(getattr(raw, "type", "") or "")
        content = getattr(raw, "content", None)
        raw_metadata = getattr(raw, "metadata", None)
    metadata = dict(raw_metadata) if isinstance(raw_metadata, dict) else {}
    metadata["action_id"] = action_id
    if event_type == "execution_started" and not metadata.get("run_id"):
        # An inferred display ID must not authenticate the original executor receipt.
        metadata["unverified_run_id"] = True
    metadata.setdefault("run_id", run_id)
    metadata["language"] = metadata.get("language") or language
    metadata["profile_id"] = metadata.get("profile_id") or profile_id
    return {"type": event_type, "content": content, "metadata": metadata}


def _raw_event_identity(raw: Any) -> tuple[str, dict[str, Any]]:
    if isinstance(raw, dict):
        event_type = str(raw.get("type") or "")
        raw_metadata = raw.get("metadata")
    else:
        event_type = str(getattr(raw, "type", "") or "")
        raw_metadata = getattr(raw, "metadata", None)
    return event_type, dict(raw_metadata) if isinstance(raw_metadata, dict) else {}


def _error_payload(
    error_code: str,
    message: str,
    *,
    action_id: str,
    run_id: str,
    language: str,
    profile_id: str,
    **details: Any,
) -> dict[str, Any]:
    return {
        "type": "error",
        "content": message,
        "metadata": {
            "error_code": error_code,
            "retryable": False,
            "action_id": action_id,
            "run_id": run_id,
            "language": language,
            "profile_id": profile_id,
            **details,
        },
    }
