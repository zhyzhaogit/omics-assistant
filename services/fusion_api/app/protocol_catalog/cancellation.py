"""Confirm all child processes before releasing a protocol's parent session."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from omics_assistant.agent.events import AgentEvent, error_event
from omics_assistant.agent.execution_receipts import execution_stop_uncertain
from services.fusion_api.app.artifact_helpers import _reconcile_workspace_artifacts
from services.fusion_api.app.main_models import EventRecord
from services.fusion_api.app.protocol_catalog.execution import protocol_stage_run_ids

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from omics_assistant.agent.executor_client import ExecutorClient
    from services.fusion_api.app.main_models import ChatSession, RunRecord
    from services.fusion_api.app.run_manager import RunManager
    from services.fusion_api.app.storage import FusionStorage

_logger = logging.getLogger(__name__)


def settle_protocol_cancellation(
    storage: FusionStorage,
    manager: RunManager,
    make_executor: Callable[[], ExecutorClient | None],
    workspace_root: Path,
    session: ChatSession,
    run: RunRecord,
) -> None:
    try:
        executor = make_executor()
        if executor is None:
            return
        stage_ids = protocol_stage_run_ids(run.metadata["protocol_id"], run.id)
    except Exception:
        _logger.exception("Unable to resolve cancellation targets for protocol %s", run.id)
        return

    # Fence even stages that have not started. A pending dispatch can reach the
    # executor after the API worker has already observed the cancellation.
    terminated = True
    reset = False
    for stage_id in stage_ids:
        try:
            ack = executor.cancel_run(stage_id, fence=True)
            if (
                ack.get("accepted") is not True
                or ack.get("terminated") is not True
                or ack.get("run_id", stage_id) != stage_id
                or ack.get("cancelled", True) is not True
                or ack.get("unverified_run_id", False) is not False
                or execution_stop_uncertain(ack)
            ):
                terminated = False
            reset |= ack.get("namespace_reset") is True
        except Exception:
            _logger.warning("Missing executor termination proof for %s", stage_id, exc_info=True)
            terminated = False
    if not terminated:
        return

    with manager.cancel_guard(run.id):
        request = storage.cancellation_request(session.id, run.id)
        current = storage.get_run(session.id, run.id)
        if request is None or current is None or current.status not in {"running", "awaiting_approval", "queued"}:
            return
        # On restart no local worker remains to finish the receipt.
        if manager.is_active(run.id) and "protocol_execution" not in current.metadata:
            return
        terminal = []
        try:
            _reconcile_workspace_artifacts(
                storage, session, workspace_root, current.metadata.get("workspace_snapshot") or {}, run_id=run.id
            )
        except Exception:
            _logger.exception("Unable to archive partial protocol results for %s", run.id)
            terminal.append(
                error_event(
                    "finalization_failed",
                    "Failed to finalize partial protocol results.",
                    session_id=session.id,
                    run_id=run.id,
                )
            )
        message = "Executor confirmed termination of all protocol stages."
        cancelled = AgentEvent(
            type="run_cancelled",
            session_id=session.id,
            run_id=run.id,
            content=message,
            metadata={
                "cancelled_by": request.metadata.get("cancelled_by") or "user",
                "accepted": True,
                "terminated": True,
                "namespace_reset": reset,
                "stage_run_ids": list(stage_ids),
            },
        )
        done = AgentEvent(type="done", session_id=session.id, run_id=run.id, metadata={"ok": False})
        records = tuple(EventRecord.from_event(session.id, run.id, event) for event in (*terminal, cancelled, done))
        if storage.cancel_run(session.id, run.id, error_summary=message, terminal_events=records):
            manager.request_cancel(run.id)
