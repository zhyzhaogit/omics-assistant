from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from services.fusion_api.app.main_models import EventRecord
    from services.fusion_api.app.storage import FusionStorage

DEFAULT_EVENT_LIMIT = 200
MAX_EVENT_LIMIT = 1000


def build_events_page(
    storage: FusionStorage,
    *,
    session_id: str,
    run_id: str | None = None,
    after_sequence: int = 0,
    limit: int = DEFAULT_EVENT_LIMIT,
    events: list[EventRecord] | None = None,
) -> dict[str, Any]:
    if after_sequence < 0 or limit < 1 or limit > MAX_EVENT_LIMIT:
        raise ValueError("invalid_pagination")
    events = storage.list_events(session_id, run_id) if events is None else events
    filtered = [event for event in events if event.sequence > after_sequence]
    page = filtered[:limit]
    next_after_sequence = page[-1].sequence if page else after_sequence
    return {
        "events": [event.to_dict() for event in page],
        "pagination": {
            "after_sequence": after_sequence,
            "limit": limit,
            "next_after_sequence": next_after_sequence,
            "has_more": len(filtered) > len(page),
        },
    }
