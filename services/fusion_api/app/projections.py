from __future__ import annotations

from typing import TYPE_CHECKING, Any

from omics_assistant.memory import GovernedMemoryService, MemoryRecallQuery
from services.fusion_api.app.follow_ups import build_follow_up_suggestions
from services.fusion_api.app.governance_pipeline import current_session_contract
from services.fusion_api.app.run_context import history_digests
from services.fusion_api.app.run_evidence import latest_analysis_run, report_for_run

if TYPE_CHECKING:
    from pathlib import Path

    from services.fusion_api.app.main_models import ChatSession, RunRecord, StoredPlanStep
    from services.fusion_api.app.storage import FusionStorage


def build_session_projection(
    storage: FusionStorage,
    session: ChatSession,
    *,
    workspace: Path | None = None,
) -> dict[str, Any]:
    """Build the compact Fusion Web hydration payload for a stored session."""
    contract = current_session_contract(storage, session, workspace)
    runs = storage.list_runs(session.id)
    latest_sequence_by_run, event_count = storage.get_event_summary(session.id)
    plan_approval = storage.get_plan_approval(session.id)
    analysis_run = latest_analysis_run(storage, session.id, runs=runs)
    analysis = analysis_run.metadata["governance"] if analysis_run else None
    signoff = None
    warnings = []
    if analysis_run:
        try:
            signoff = report_for_run(analysis_run).get("signoff")
        except ValueError as exc:
            warnings.append(str(exc))
    note = storage.get_session_note_for_user(session.id, session.owner_user_id)
    feedback_map = storage.list_message_feedback_for_user(session.id, session.owner_user_id)
    follow_ups = build_follow_up_suggestions(storage, session, runs=runs)
    runs_by_id = {run.id: run for run in runs}
    session_data = session.to_dict()
    digests = history_digests(session.messages)
    prefixes = {}
    for index, message in enumerate(session_data["messages"]):
        run = runs_by_id.get(message.get("run_id"))
        if not run:
            continue
        if message["role"] == "assistant" and run.status == "completed" and run.frozen_report() is not None:
            message["has_report"] = True
        elif message["role"] == "user":
            prefixes[run.id] = digests[index]
            anchor = run.metadata.get("history_anchor", run.id)
            if run.can_retry() and anchor in prefixes and prefixes[anchor] == run.metadata.get("history_sha256"):
                message["can_retry"] = True
    return {
        "session": session_data,
        "messages": session_data["messages"],
        "notes": note or {"session_id": session.id, "content": "", "updated_at": None},
        "feedback": {str(idx): val for idx, val in feedback_map.items()},
        "follow_ups": follow_ups,
        "runs": [run.to_dict() for run in runs],
        "active_run": _active_run(runs),
        "events": {"latest_sequence_by_run": latest_sequence_by_run, "count": event_count},
        "plan": {"steps": [step.to_dict() for step in _active_plan_steps(session)]},
        "plan_approval": plan_approval.to_dict() if plan_approval else None,
        "files": [file.to_dict() for file in session.files],
        "artifacts": [artifact.to_dict() for artifact in session.artifacts],
        "replays": [
            {
                "id": replay.share_id,
                "replay_id": replay.id,
                "session_id": replay.session_id,
                "view_url": f"/replay/{replay.share_id}/view",
                "created_at": replay.created_at,
            }
            for replay in storage.list_replays_for_session(session.id)
        ],
        "governance": {
            "contract": contract,
            "analysis_run_id": analysis_run.id if analysis_run else None,
            "analysis_contract": analysis["contract"] if analysis else None,
            "manifest": analysis["manifest"] if analysis else storage.get_dataset_manifest(session.id),
            "validation_results": analysis["validation_results"]
            if analysis
            else storage.get_validation_results(session.id),
            "claims": analysis["claims"] if analysis else [],
            "evidences": analysis["evidences"] if analysis else [],
            "research_brief": analysis["research_brief"] if analysis else None,
            "critic_review": analysis["critic_review"] if analysis else None,
            "signoff": signoff,
            "warnings": warnings,
            "memories": [
                m.to_dict()
                for m in GovernedMemoryService(storage).recall_memories(
                    MemoryRecallQuery(
                        project_id=session.project_id,
                        session_id=session.id,
                        target_organism=(contract or {}).get("organism") or "human",
                        target_assay=(contract or {}).get("modality"),
                        target_condition=(contract or {}).get("comparison"),
                    )
                )
            ],
        },
    }


def _active_run(runs: list[RunRecord]) -> dict[str, Any] | None:
    active = [run for run in runs if run.status in {"queued", "running", "awaiting_approval"}]
    if not active:
        return None
    return sorted(active, key=lambda run: (run.started_at, run.id), reverse=True)[0].to_dict()


def _active_plan_steps(session: ChatSession) -> list[StoredPlanStep]:
    return [step for step in session.plan_steps if step.archived_at is None]
