"""Shared execution and evidence lifecycle for new and checkpoint-resumed chat runs."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

from omics_assistant.agent.events import AgentEvent, error_event
from omics_assistant.agent.execution_receipts import ExecutionLedger, runtime_done_succeeded
from omics_assistant.agent.failure_tracker import sanitize_failure_message
from services.fusion_api.app.artifact_helpers import discard_retry_workspace, retry_input_paths
from services.fusion_api.app.governance_pipeline import persist_session_evidence
from services.fusion_api.app.main_models import EventRecord, StoredMessage
from services.fusion_api.app.plan_sync import _apply_plan_event
from services.fusion_api.app.run_context import verify_execution_inputs
from services.fusion_api.app.runtime_provenance import normalize_runtime_provenance

if TYPE_CHECKING:
    import threading
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from services.fusion_api.app.deps import FusionAppDeps
    from services.fusion_api.app.main_models import ChatSession, RunRecord
    from services.fusion_api.app.run_manager import RunManager
    from services.fusion_api.app.storage import FusionStorage

_logger = logging.getLogger(__name__)
_INTERRUPTED = {
    "runtime_unavailable",
    "protocol_error",
    "runtime_stream_timeout",
    "executor_stream_incomplete",
    "executor_execution_failed",
    "executor_profile_runner_unavailable",
}


def _check_evidence_identity(event: AgentEvent, sid: str, rid: str) -> AgentEvent:
    """Check the original receipt before normalizing IDs for the event stream."""
    metadata = event.metadata or {}
    snapshot = metadata.get("provenance")
    same_snapshot = not isinstance(snapshot, dict) or (
        snapshot.get("session_id") in (None, sid) and snapshot.get("run_id") in (None, rid)
    )
    if same_snapshot and event.session_id in (None, sid) and metadata.get("session_id") in (None, sid):
        if event.run_id in (None, rid) and metadata.get("run_id") in (None, rid):
            if event.type in {"execution_started", "execution_completed"} and metadata.get("run_id") is None:
                return replace(event, metadata={**metadata, "unverified_run_id": True})
            return event
        # A runtime may use its own ID for progress. Preserve that display event
        # without letting the normalized identifier authenticate an execution.
        if event.type == "execution_started" and event.run_id and event.run_id == metadata.get("run_id"):
            return replace(event, metadata={**metadata, "unverified_run_id": True})
    return error_event(
        "runtime_evidence_identity_mismatch",
        "Runtime evidence identity does not match the current session and run.",
        session_id=sid,
        run_id=rid,
    )


def termination_event(request: EventRecord, acknowledgement: dict[str, bool]) -> AgentEvent:
    source = request.metadata.get("cancelled_by") or "user"
    reason = "Cancelled by user." if source == "user" else request.payload.get("content")
    return AgentEvent(
        type="run_cancelled",
        session_id=request.session_id,
        run_id=request.run_id,
        content=reason or "Cancellation confirmed by runtime.",
        metadata={"cancelled_by": source, **acknowledgement},
    )


def cancel_with_partial_results(
    storage: FusionStorage,
    deps: FusionAppDeps,
    workspace_root: Path,
    session: ChatSession,
    run: RunRecord,
    reason: str | None,
    terminal_events: tuple[EventRecord, ...],
) -> RunRecord | None:
    """Archive before releasing the reservation. The caller holds the run's cancel guard."""
    sid, rid = session.id, run.id
    retry = bool(run.metadata.get("retry_run_id"))
    try:
        before = deps.run_workspace_snapshot(run.metadata)
        if not retry and "workspace_snapshot" in run.metadata and before != run.metadata["workspace_snapshot"]:
            raise ValueError("Incomplete workspace snapshot.")
        deps.reconcile_workspace_artifacts(storage, session, workspace_root, before, run_id=rid, retry=retry)
    except Exception:
        _logger.exception("Failed to archive partial results for cancelled run %s", rid)
        failure = error_event("finalization_failed", "Failed to archive partial results.", session_id=sid, run_id=rid)
        records = (EventRecord.from_event(sid, rid, failure), *terminal_events)
        return storage.cancel_run(sid, rid, error_summary=reason, terminal_events=records)
    cancelled = storage.cancel_run(sid, rid, error_summary=reason, terminal_events=terminal_events)
    if retry and cancelled is not None:
        discard_retry_workspace(workspace_root, session, rid)
    return cancelled


def confirm_runtime_termination(
    storage: FusionStorage,
    manager: RunManager,
    deps: FusionAppDeps,
    workspace_root: Path,
    session: ChatSession,
    run: RunRecord,
    acknowledgement: dict[str, bool],
) -> AgentEvent | None:
    """Commit proof even if archiving partial outputs fails."""
    if not acknowledgement["terminated"]:
        return None
    sid, rid = session.id, run.id
    with manager.cancel_guard(rid):
        request = storage.cancellation_request(sid, rid)
        if request is None or storage.get_run_status(sid, rid) not in {"running", "awaiting_approval", "queued"}:
            return None
        event = termination_event(request, acknowledgement)
        records = (EventRecord.from_event(sid, rid, event),)
        if cancel_with_partial_results(storage, deps, workspace_root, session, run, event.content, records):
            manager.request_cancel(rid)
            return event
        return None


@dataclass(slots=True)
class RunStream:
    events: Iterator[AgentEvent]
    checkpoint: dict[str, Any]


@dataclass(slots=True)
class RunOutcome:
    ok: bool = True
    error_summary: str | None = None
    pending_done: AgentEvent | None = None
    interrupted: bool = False
    termination: dict[str, bool] | None = None
    plan_rejected: bool = False
    pending_final: AgentEvent | None = None
    deltas: list[str] = field(default_factory=list)

    def discard_answer(self) -> None:
        self.pending_final = None
        self.deltas.clear()

    def answer_content(self) -> str:
        if self.pending_final is not None:
            return self.pending_final.content or ""
        return "".join(self.deltas) if self.ok else ""

    def observe_done(self, event: AgentEvent) -> None:
        self.pending_done = event
        if event.metadata.get("rejected") is True:
            self.plan_rejected = True
        # All successful done events have passed the action ledger. In particular,
        # a prior executor rejection can now be cleared by a verified retry.
        # A concurrent cancellation may still be rejected. Resolve it under
        # cancel_guard in _finalize before committing this candidate.
        self.ok = event.metadata["ok"] and not self.plan_rejected and not self.interrupted
        if self.ok:
            self.error_summary = None


@dataclass(slots=True)
class RunWorker:
    storage: FusionStorage
    manager: RunManager
    deps: FusionAppDeps
    workspace_root: Path
    heartbeat_seconds: float
    runtime_budget_seconds: float
    worker_instance_id: str | None
    cancel_runtime: Callable[[str, str], dict[str, bool]]
    request_interruption: Callable[[str, str, str, str], None]
    session: ChatSession
    run_id: str
    workspace_before: dict[str, dict[str, int]]
    open_stream: Callable[[], RunStream]
    resumed: bool = False

    def fail_start(self, exc: Exception) -> None:
        sid, rid = self.session.id, self.run_id
        message = sanitize_failure_message(str(exc))[:500] or "Unable to start the run worker."
        error = error_event("worker_start_failed", message, session_id=sid, run_id=rid)
        done = AgentEvent(type="done", session_id=sid, run_id=rid, metadata={"ok": False})
        records = tuple(EventRecord.from_event(sid, rid, event) for event in (error, done))
        self.storage.complete_run(sid, rid, status="failed", error_summary=message, terminal_events=records)
        # No computation has started. A resumed worker can already have outputs.
        if not self.resumed:
            run = self.storage.get_run(sid, rid)
            if run and run.status == "failed" and run.metadata.get("retry_run_id"):
                discard_retry_workspace(self.workspace_root, self.session, rid)
        self.manager.notify(rid)

    def __call__(self, cancel_event: threading.Event) -> None:
        state = RunOutcome()
        sid, rid = self.session.id, self.run_id
        if not self.resumed:
            # Initial input/skill preparation returns a lazy event iterator. A local
            # failure here has no running computation to cancel or await proof for.
            try:
                stream = self.open_stream()
            except Exception as exc:
                self.fail_start(exc)
                return
        try:
            if self.resumed:
                self.storage.touch_run_heartbeat(sid, rid, worker_instance_id=self.worker_instance_id)
                stream = self.open_stream()
            if not cancel_event.is_set() and self.storage.get_run_status(sid, rid) != "cancelled":
                self._consume(stream, cancel_event, state)
            current = self.storage.get_run(sid, rid)
            if state.plan_rejected:
                state.ok = False
                state.error_summary = (
                    state.error_summary or (current.error_summary if current else None) or "Plan rejected by user."
                )
            elif cancel_event.is_set() or (current is not None and current.status == "cancelled"):
                state.ok = False
                state.error_summary = (current.error_summary if current else None) or "Run cancelled by user."
                self._record_fallback_cancelled_event_if_missing(state.error_summary)
            elif state.termination is not None:
                state.ok = False
            elif state.ok and state.pending_done is None:
                raise RuntimeError("Runtime stream ended without a completion receipt.")
            elif state.ok and current is not None and current.status == "awaiting_approval" and current.checkpoint_json:
                # A runtime may suspend after handing off a plan for review.
                return
            elif state.ok and not state.answer_content().strip():
                # The runtime has already acknowledged completion. Waiting for a
                # second stop receipt would keep the session reserved indefinitely.
                state.ok = False
                state.discard_answer()
                state.error_summary = "Runtime ended without an answer."
                self._append(
                    error_event("invalid_runtime_completion", state.error_summary, session_id=sid, run_id=rid),
                    error_summary=state.error_summary,
                )
        except Exception as exc:
            state.ok = False
            state.discard_answer()
            state.error_summary = sanitize_failure_message(str(exc)) or "Runtime execution failed."
            state.interrupted = True
            self.request_interruption(sid, rid, state.error_summary, "runtime_interruption")
            _logger.exception("Runtime failed for run %s", rid)
            failed = error_event("runtime_exception", state.error_summary, session_id=sid, run_id=rid)
            self._append(failed, error_summary=state.error_summary)
        finally:
            self._finalize(state)

    def _append(self, event: AgentEvent, *, error_summary: str | None = None) -> None:
        record = EventRecord.from_event(self.session.id, self.run_id, event, error_summary=error_summary)
        self.storage.append_next_event(record)
        self.manager.notify(self.run_id)

    def _record_fallback_cancelled_event_if_missing(self, summary: str) -> None:
        sid, rid = self.session.id, self.run_id
        if self.storage.has_cancellation_request(sid, rid):
            return
        if any(event.type == "run_cancelled" for event in self.storage.list_events(sid, rid)):
            return
        self._append(
            AgentEvent(
                type="run_cancelled", session_id=sid, run_id=rid, content=summary, metadata={"cancelled_by": "user"}
            )
        )

    def _cancelled(self, state: RunOutcome) -> bool:
        sid, rid = self.session.id, self.run_id
        if self.storage.has_cancellation_request(sid, rid):
            acknowledgement = self.cancel_runtime(sid, rid)
            if acknowledgement["terminated"]:
                state.termination = acknowledgement
                return True
        if self.storage.get_run_status(sid, rid) != "cancelled":
            return False
        approval = self.storage.get_plan_approval(sid)
        if approval is not None and approval.run_id == rid and approval.status == "rejected":
            state.plan_rejected = True
        else:
            self.cancel_runtime(sid, rid)
        return True

    def _consume(self, stream: RunStream, cancel_event: threading.Event, state: RunOutcome) -> None:
        sid, rid = self.session.id, self.run_id
        suppress_noise = stream.checkpoint.get("suppress_lifecycle_noise", False)
        context = stream.checkpoint.get("task_context") or {}
        invalid = context.get("invalid_selected_skills")
        if invalid and not self.resumed:
            reasons = {"disabled": "已禁用", "unavailable": "不可用", "empty_id": "空标识"}
            details = "、".join(f"{item['id'] or '（空）'}（{reasons[item['reason']]}）" for item in invalid)
            selected = context["selected_skill_ids"]
            self._append(
                AgentEvent(
                    type="trace",
                    session_id=sid,
                    run_id=rid,
                    content=f"以下技能未加载：{details}。" + ("" if selected else "本次未预加载任何技能。"),
                    metadata={
                        "phase": "skill_selection_warning",
                        "invalid_selected_skills": invalid,
                        "selected_skill_ids": selected,
                    },
                )
            )
        execution = ExecutionLedger(rid)
        if self.resumed:
            # Approval pauses the same run. Replay in sequence, including executor
            # rejections recorded as errors, before evaluating any new receipts.
            for record in self.storage.list_events(sid, rid):
                execution.observe(AgentEvent(type=record.type, metadata=dict(record.metadata)))
        reported = []
        last_heartbeat = 0.0
        for raw in self.deps.stream_with_runtime_heartbeats(
            stream.events,
            session_id=sid,
            run_id=rid,
            heartbeat_seconds=self.heartbeat_seconds,
            max_seconds=self.runtime_budget_seconds,
            cancel_event=cancel_event,
            is_paused=lambda: self.storage.get_run_status(sid, rid) == "awaiting_approval",
        ):
            now = time.monotonic()
            if raw.type in {"heartbeat", "enter_plan_mode"} or now - last_heartbeat >= 2.0:
                self.storage.touch_run_heartbeat(sid, rid, worker_instance_id=self.worker_instance_id)
                last_heartbeat = now
            if self._cancelled(state):
                break
            raw = _check_evidence_identity(raw, sid, rid)
            if raw.type == "execution_completed":
                raw = replace(raw, metadata=dict(raw.metadata))
            execution.observe(raw)
            if execution.has_unresolved and raw.type in {"enter_plan_mode", "done"}:
                break
            if state.pending_done is not None:
                # Fusion can emit a heartbeat while the runtime closes its transport.
                if raw.type == "trace" and raw.metadata.get("phase") == "runtime_heartbeat":
                    continue
                raw = error_event(
                    "invalid_runtime_completion",
                    "Unexpected event after runtime completion.",
                    session_id=sid,
                    run_id=rid,
                )
            elif raw.type == "done" and (
                type(raw.metadata.get("ok")) is not bool
                or raw.metadata.get("unverified_run_id")
                or (
                    raw.metadata["ok"] and (not runtime_done_succeeded(raw.metadata) or not execution.permits_success())
                )
            ):
                raw = error_event(
                    "invalid_runtime_completion", "Invalid runtime completion receipt.", session_id=sid, run_id=rid
                )
            event = self.deps.event_with_run_id(self.deps.sanitize_runtime_event(raw), rid)
            if self.deps.is_runtime_provenance_event(event):
                event = self._provenance(event)
                provenance = event.metadata.get("provenance")
                if provenance in reported:
                    continue
                reported.append(provenance)
                if self.resumed:
                    event.metadata.update(resumed=True, approval_id=stream.checkpoint.get("approval_id"))
            if suppress_noise and self.deps.is_lifecycle_noise_event(event):
                continue
            if event.type == "done":
                # A negative done alone cannot turn an earlier success claim
                # into an explanation of a failure the runtime never reported.
                if not event.metadata["ok"] and execution.permits_success():
                    state.discard_answer()
                state.observe_done(event)
                continue
            if event.type == "final_answer":
                # Keep the candidate private until the terminal transaction.
                state.pending_final = replace(event, session_id=sid, metadata=dict(event.metadata))
                continue
            if event.type == "enter_plan_mode":
                # The runtime can request a second decision before the first
                # HTTP acknowledgement has been committed by the control plane.
                with self.manager.cancel_guard(rid):
                    if self.storage.has_cancellation_request(sid, rid) or self._cancelled(state):
                        break
                    self._observe(event, stream.checkpoint, state)
                continue
            _apply_plan_event(self.storage, sid, event)
            if event.type == "artifact_created":
                event = self._archive(event, retry=bool(context.get("retry_run_id")))
                if event is None:
                    continue
                if event.type == "error":
                    execution.observe(event)
            self._observe(event, stream.checkpoint, state)
            error = state.error_summary if event.type in {"error", "failure_converged"} else None
            self._append(event, error_summary=error)
            if event.type == "error" and event.metadata.get("error_code") in {
                "runtime_evidence_identity_mismatch",
                "invalid_runtime_completion",
            }:
                break

        if execution.has_unresolved and not state.interrupted and state.termination is None:
            state.plan_rejected = False
            failure = error_event(
                "executor_stream_incomplete",
                "Executor action ended without a confirmed terminal result.",
                session_id=sid,
                run_id=rid,
                details={"execution_uncertain": True},
            )
            self._observe(failure, stream.checkpoint, state)
            self._append(failure, error_summary=state.error_summary)

        # An earlier checkpoint's environment cannot attest to a silent resume.
        if self.resumed and not reported and state.pending_done is not None:
            self._append(
                AgentEvent(
                    type="trace",
                    session_id=sid,
                    run_id=rid,
                    metadata={"phase": "runtime_provenance", "resumed": True, "provenance_status": "not_reported"},
                )
            )

    def _provenance(self, event: AgentEvent) -> AgentEvent:
        sid, rid = self.session.id, self.run_id
        metadata = dict(event.metadata)
        provenance = normalize_runtime_provenance(metadata.pop("provenance", None), run_id=rid)
        if provenance is None:
            metadata["provenance_status"] = "not_reported"
        else:
            metadata["provenance"] = provenance
            current = self.storage.get_run(sid, rid)
            if current and "provenance" not in current.metadata:
                self.storage.save_run_snapshot(sid, rid, key="provenance", snapshot=provenance)
        return replace(event, metadata=metadata)

    def _archive(self, event: AgentEvent, *, retry: bool) -> AgentEvent | None:
        sid, rid = self.session.id, self.run_id
        current = self.storage.get_session(sid, include_traces=False) or self.session
        if retry:
            if str((event.metadata or {}).get("path") or "") in retry_input_paths(self.storage, sid, rid):
                return None
        elif self.deps.is_registered_input_artifact(event, current):
            return None
        artifact = self.deps.artifact_from_event(event)
        if artifact is None:
            return error_event(
                "unsafe_artifact_path",
                "Runtime produced an unsafe artifact path.",
                session_id=sid,
                run_id=rid,
                details={"retryable": False},
            )
        source_path = artifact.path
        snapshot = self.deps.snapshot_run_artifact(self.workspace_root, self.session, artifact, rid, retry)
        # Reconciliation can register an early announcement once the bytes exist.
        if snapshot is None or any(item.path == snapshot.path for item in current.artifacts):
            return None
        self.storage.add_file(sid, snapshot, kind="artifact")
        return replace(event, metadata={**event.metadata, **snapshot.to_dict(), "source_path": source_path})

    def _observe(self, event: AgentEvent, checkpoint: dict[str, Any], state: RunOutcome) -> None:
        sid, rid = self.session.id, self.run_id
        metadata = event.metadata or {}
        if event.type in {
            "tool_call_started",
            "tool_result",
            "execution_started",
            "execution_stdout",
            "execution_stderr",
            "execution_completed",
            "error",
            "failure_converged",
            "enter_plan_mode",
        }:
            state.discard_answer()
        if event.type == "enter_plan_mode":
            _apply_plan_event(
                self.storage,
                sid,
                event,
                checkpoint={
                    **checkpoint,
                    "approval_id": metadata.get("approval_id"),
                    "approval_kind": metadata.get("approval_kind") or "plan",
                    "plan_id": metadata.get("plan_id"),
                    "summary": event.content or "",
                    "steps": metadata.get("steps") or [],
                    "inspected_context": metadata.get("inspected_context"),
                    "package_request": metadata.get("package_request"),
                },
            )
            self.manager.notify(rid)
        elif event.type == "trace" and metadata.get("phase") == "plan_rejected_terminated":
            state.plan_rejected = True
            state.ok = False
            state.error_summary = str(metadata.get("feedback") or "Plan rejected by user.")
        elif event.type in {"error", "failure_converged"}:
            code = metadata.get("error_code")
            if code == "plan_approval_timeout" and metadata.get("approval_id"):
                self.storage.decide_plan_approval(
                    sid, str(metadata["approval_id"]), status="expired", reason="Plan approval timed out."
                )
            state.ok = False
            state.error_summary = event.content or code
            if code in _INTERRUPTED or (
                code == "run_cancelled" and not self.storage.has_cancellation_request(sid, rid)
            ):
                state.interrupted = True
                self.request_interruption(
                    sid, rid, state.error_summary or "Runtime stream interrupted.", "runtime_interruption"
                )
        elif event.type == "assistant_delta" and event.content:
            state.deltas.append(event.content)

    def _finalize(self, state: RunOutcome) -> None:
        sid, rid = self.session.id, self.run_id
        # Confirm termination before any fallible archival work. Preserve a
        # one-shot acknowledgement even if the runtime forgets this run.
        cancelled = self.storage.get_run_status(sid, rid) == "cancelled"
        if not cancelled and not state.plan_rejected and state.termination is None:
            requested = self.storage.has_cancellation_request(sid, rid)
            if requested or not state.ok:
                ack = self.cancel_runtime(sid, rid)
                if ack["terminated"]:
                    state.termination = ack

        with self.manager.cancel_guard(rid):
            current = self.storage.get_run(sid, rid)
            if current is None:
                return
            request = self.storage.cancellation_request(sid, rid)
            # A pending stop can still be writing the workspace. The confirmed
            # termination path handles recovery and archives the partial results.
            if request is not None and state.termination is None and current.status != "cancelled":
                return
            if current.status == "awaiting_approval" and current.checkpoint_json and state.ok and request is None:
                return
            retry = bool(current.metadata.get("retry_run_id"))
            archived = False
            terminal: list[AgentEvent] = []
            try:
                if current.status != "cancelled":
                    self.deps.reconcile_workspace_artifacts(
                        self.storage, self.session, self.workspace_root, self.workspace_before, run_id=rid, retry=retry
                    )
                    archived = True
                    if state.ok and request is None:
                        if retry:
                            verify_execution_inputs(self.deps, self.workspace_root, self.session, current)
                        self._freeze_evidence(current)
            except Exception as exc:
                state.ok = False
                state.discard_answer()
                state.error_summary = sanitize_failure_message(str(exc)) or "Result finalization failed."
                _logger.exception("Failed to finalize run %s", rid)
                terminal.append(error_event("finalization_failed", state.error_summary, session_id=sid, run_id=rid))

            if current.status == "cancelled":
                # The API already committed the receipt. Close the worker's stream.
                state.ok = False
            elif request is not None:
                state.ok = False
                assert state.termination is not None
                receipt = termination_event(request, state.termination)
                terminal.append(receipt)
                state.error_summary = receipt.content
            elif state.ok:
                self._sync_evidence(current, terminal)

            self._commit_terminal_state(state, terminal, current.status, request is not None)
            if retry and archived and self.storage.get_run_status(sid, rid) in {"completed", "failed", "cancelled"}:
                discard_retry_workspace(self.workspace_root, self.session, rid)

    def _freeze_evidence(self, current: RunRecord) -> None:
        sid, rid = self.session.id, self.run_id
        if "governance" in current.metadata or "input_context" not in current.metadata:
            return
        run_events = self.storage.list_evidence_events(sid, rid)
        if not self.deps.has_analysis_evidence(self.storage, sid, rid, run_events=run_events):
            return
        workspace = self.deps.ensure_workspace_dir(self.workspace_root, self.session.workspace_path or sid)
        evidence = self.deps.finalize_session_governance(
            self.storage,
            sid,
            workspace_dir=workspace,
            run_id=rid,
            run_events=run_events,
            input_context=current.metadata["input_context"],
            persist=False,
        )
        self.storage.save_run_snapshot(sid, rid, key="governance", snapshot=evidence)
        current.metadata["governance"] = evidence

    def _sync_evidence(self, run: RunRecord, terminal: list[AgentEvent]) -> None:
        sid, rid = self.session.id, self.run_id
        if "governance" not in run.metadata:
            return
        try:
            persist_session_evidence(self.storage, sid, run.metadata["governance"])
        except Exception:
            _logger.exception("Secondary session summary sync failed for run %s", rid)
            terminal.append(
                AgentEvent(
                    type="trace",
                    session_id=sid,
                    run_id=rid,
                    content="Analysis completed; session summary sync failed. Frozen run evidence remains available.",
                    metadata={"phase": "session_cache_sync_failed", "non_authoritative": True},
                )
            )

    def _commit_terminal_state(
        self, state: RunOutcome, terminal: list[AgentEvent], status: str, cancellation_requested: bool
    ) -> None:
        sid, rid = self.session.id, self.run_id
        done_meta = {**(state.pending_done.metadata if state.pending_done else {}), "ok": state.ok}
        if state.plan_rejected:
            done_meta["rejected"] = True
        cancelling = state.plan_rejected or cancellation_requested
        message = None
        if status != "cancelled" and not cancelling and state.pending_done is not None:
            content = state.answer_content()
            if content.strip():
                message = StoredMessage(role="assistant", content=content, run_id=rid)
                if state.pending_final is not None:
                    terminal.append(replace(state.pending_final, timestamp=message.created_at))
        done = AgentEvent(type="done", session_id=sid, run_id=rid, metadata=done_meta)
        if status == "cancelled":
            self._append(done)
            return
        terminal.append(done)
        records = tuple(EventRecord.from_event(sid, rid, event) for event in terminal)
        if cancelling:
            self.storage.cancel_run(sid, rid, error_summary=state.error_summary, terminal_events=records)
        else:
            _apply_plan_event(self.storage, sid, done)
            self.storage.complete_run(
                sid,
                rid,
                status="completed" if state.ok else "failed",
                error_summary=state.error_summary,
                terminal_events=records,
                assistant_message=message,
            )
        self.manager.notify(rid)
