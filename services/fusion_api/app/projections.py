from __future__ import annotations

from typing import TYPE_CHECKING, Any

from biomni.memory import GovernedMemoryService, MemoryRecallQuery

from services.fusion_api.app.governance_pipeline import current_session_contract

if TYPE_CHECKING:
    from pathlib import Path

    from services.fusion_api.app.main_models import ChatSession, RunRecord, StoredPlanStep
    from services.fusion_api.app.storage import FusionStorage


def build_session_projection(
    storage: FusionStorage, session: ChatSession, *, workspace: Path | None = None,
) -> dict[str, Any]:
    """Build the compact Fusion Web hydration payload for a stored session."""
    contract = current_session_contract(storage, session, workspace)
    runs = storage.list_runs(session.id)
    events = storage.list_events(session.id)
    latest_sequence_by_run: dict[str, int] = {}
    for event in events:
        latest_sequence_by_run[event.run_id] = max(latest_sequence_by_run.get(event.run_id, 0), event.sequence)
    plan_approval = storage.get_plan_approval(session.id)
    return {
        "session": session.to_dict(),
        "messages": [message.to_dict() for message in session.messages],
        "runs": [run.to_dict() for run in runs],
        "active_run": _active_run(runs),
        "events": {"latest_sequence_by_run": latest_sequence_by_run, "count": len(events)},
        "plan": {"steps": [step.to_dict() for step in _active_plan_steps(session)]},
        "plan_approval": plan_approval.to_dict() if plan_approval else None,
        "files": [file.to_dict() for file in session.files],
        "artifacts": [artifact.to_dict() for artifact in session.artifacts],
        "replays": [],
        "governance": {
            "contract": contract,
            "manifest": storage.get_dataset_manifest(session.id),
            "validation_results": storage.get_validation_results(session.id),
            "claims": storage.get_claims(session.id),
            "evidences": storage.get_evidences(session.id),
            "research_brief": storage.get_research_brief(session.id),
            "critic_review": storage.get_critic_review(session.id),
            "signoff": storage.get_signoff(session.id),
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
    active = [run for run in runs if run.status in {"queued", "running"}]
    if not active:
        return None
    return sorted(active, key=lambda run: (run.started_at, run.id), reverse=True)[0].to_dict()


def _active_plan_steps(session: ChatSession) -> list[StoredPlanStep]:
    return [step for step in session.plan_steps if step.archived_at is None]
