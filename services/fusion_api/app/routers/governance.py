"""Governance, scientific report, dossier export, memory, and replay routes."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, Field

from omics_assistant.memory import GovernedMemoryService, MemoryRecallQuery
from omics_assistant.memory.models import MemoryScope, MemoryType
from omics_assistant.report import ScientistSignoff
from services.fusion_api.app.artifact_helpers import (
    _ensure_workspace_dir,
    _query_validation_primers,
    _safe_artifact_file,
)
from services.fusion_api.app.governance_pipeline import (
    current_session_contract,
    finalize_session_governance,
)
from services.fusion_api.app.main_models import AuthenticatedUser, ChatSession, StoredReplay
from services.fusion_api.app.replay_render import _render_replay_html
from services.fusion_api.app.run_evidence import build_run_dossier, report_for_run, select_analysis_run

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from services.fusion_api.app.deps import SessionLookup
    from services.fusion_api.app.storage import FusionStorage

_logger = logging.getLogger("biomni.fusion")


class ScientistSignoffRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str = Field(min_length=1, pattern=r"\S")
    signer_name: str = Field(min_length=1, pattern=r"\S")
    signer_role: str = Field(min_length=1, pattern=r"\S")
    decision: Literal["APPROVED_FOR_PUBLICATION", "APPROVED_WITH_CAVEATS", "REVISION_REQUESTED"]
    review_notes: str = Field(default="")


class CreateProjectMemoryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    statement: str = Field(min_length=1, max_length=4000)
    memory_type: Literal["semantic", "procedural", "episodic"] = "semantic"
    source: str = Field(default="user_input", max_length=500)
    organism: str | None = None
    assay: str | None = None
    condition: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ApproveScientificMemoryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    generalizable: bool = False


def build_governance_router(
    *,
    storage: FusionStorage,
    workspace_root: Path,
    current_user: Callable[[], AuthenticatedUser],
    get_session_or_404: SessionLookup,
    replay_snapshot: Callable[[ChatSession, FusionStorage], dict[str, Any]],
) -> APIRouter:
    router = APIRouter()

    def analysis_run_or_404(session_id: str, run_id: str | None):
        try:
            return select_analysis_run(storage, session_id, run_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    def present_report(run):
        report = report_for_run(run)
        evidence = run.metadata["governance"]
        report["governance"] = {
            "analysis_run_id": run.id,
            "contract": evidence.get("contract"),
            "manifest": evidence.get("manifest"),
            "validation_results": evidence.get("validation_results", []),
            "claims": evidence.get("claims", []),
            "research_brief": evidence.get("research_brief"),
            "critic_review": evidence.get("critic_review"),
        }
        return report

    @router.get("/api/v1/sessions/{session_id}/contract")
    def get_session_contract(session_id: str) -> dict[str, Any]:
        session = get_session_or_404(storage, session_id)
        workspace = workspace_root / (session.workspace_path or session.id)
        return {"contract": current_session_contract(storage, session, workspace)}

    @router.post("/api/v1/sessions/{session_id}/contract")
    def set_session_contract(session_id: str, request: dict[str, Any]) -> dict[str, Any]:
        session = get_session_or_404(storage, session_id)
        if any(
            key in request
            for key in (
                "matrix_file_id",
                "metadata_file_id",
                "design_input_hashes",
                "design_input_paths",
                "design_confirmed_at",
                "design_confirmed_by",
            )
        ):
            raise HTTPException(
                status_code=422,
                detail="Confirm input bindings through message design_context, not raw contract replacement.",
            )
        storage.save_research_contract(session_id, request)
        workspace = workspace_root / (session.workspace_path or session.id)
        return {"contract": current_session_contract(storage, session, workspace)}

    @router.post("/api/v1/sessions/{session_id}/governance/finalize")
    def trigger_finalize_governance(session_id: str) -> dict[str, Any]:
        session = get_session_or_404(storage, session_id)
        workspace_dir = _ensure_workspace_dir(workspace_root, session.workspace_path or session.id)
        finalize_session_governance(storage, session_id, workspace_dir=workspace_dir)
        return {"status": "ok", "session_id": session_id}

    @router.get("/api/v1/sessions/{session_id}/bio/validation-primers")
    def get_validation_primers(session_id: str, gene: str = "") -> dict[str, Any]:
        session = get_session_or_404(storage, session_id)
        workspace_dir = _ensure_workspace_dir(workspace_root, session.workspace_path or session.id)
        return _query_validation_primers(workspace_dir, gene)

    @router.get("/api/v1/sessions/{session_id}/scientific-report")
    def get_scientific_report(session_id: str, run_id: str | None = None) -> dict[str, Any]:
        get_session_or_404(storage, session_id)
        run = analysis_run_or_404(session_id, run_id)
        try:
            return {"report": present_report(run)}
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.get("/api/v1/sessions/{session_id}/export-dossier")
    def export_research_dossier(session_id: str, run_id: str | None = None) -> Response:
        session = get_session_or_404(storage, session_id)
        run = analysis_run_or_404(session_id, run_id)
        workspace_dir = _safe_artifact_file(workspace_root, session.workspace_path or session.id, ".")
        try:
            zip_bytes = build_run_dossier(run, workspace_dir)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        filename = f"omics_assistant_research_dossier_{session_id}_{run.id}.zip"
        return Response(
            content=zip_bytes,
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Access-Control-Expose-Headers": "Content-Disposition",
            },
        )

    @router.post("/api/v1/sessions/{session_id}/signoff")
    def submit_scientist_signoff(session_id: str, request: ScientistSignoffRequest) -> dict[str, Any]:
        session = storage.get_session_meta_for_user(session_id, current_user())
        if session is None:
            raise HTTPException(status_code=404, detail="Session not found")
        run = analysis_run_or_404(session_id, request.run_id)
        unsigned_report = run.metadata["governance"]["report"]
        signoff = ScientistSignoff(
            run_id=run.id,
            session_id=session_id,
            signer_name=request.signer_name.strip(),
            signer_role=request.signer_role.strip(),
            decision=request.decision,
            review_notes=request.review_notes,
            signed_at=datetime.now(UTC).isoformat(),
        )
        signoff.signature_hash = signoff.compute_signature_hash(unsigned_report["markdown_content"])
        signoff_record = signoff.to_dict()
        demo = run.metadata.get("use_demo_cohort") is True
        if demo:
            signoff_record["use_demo_cohort"] = True
        try:
            storage.save_run_snapshot(session_id, run.id, key="signoff", snapshot=signoff_record)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

        signed_run = analysis_run_or_404(session_id, run.id)
        if demo:
            return {
                "status": "ok",
                "signoff": signoff_record,
                "report": present_report(signed_run),
                "memory_status": "skipped_demo",
                "warnings": ["模拟数据签审已保存，仅供演示，已跳过科学记忆蒸馏。"],
            }

        memory_svc = GovernedMemoryService(storage)
        evidence = run.metadata["governance"]
        warnings = []
        for claim in evidence.get("claims", []):
            try:
                memory_svc.distill_from_session(
                    session_id=session_id,
                    contract=evidence["contract"],
                    claim=claim,
                    signoff=signoff_record,
                    project_id=session.project_id,
                )
            except Exception:
                _logger.exception("Secondary memory distillation failed for signed run %s", run.id)
                warnings.append("Signoff saved; a finding could not be added to scientific memory.")
        return {"status": "ok", "signoff": signoff_record, "report": present_report(signed_run), "warnings": warnings}

    def _is_memory_visible_to_user(
        memory: dict[str, Any], user: AuthenticatedUser, owned_project_ids: set[str]
    ) -> bool:
        proj_id = memory.get("project_id")
        if proj_id:
            return str(proj_id) in owned_project_ids
        sess_id = memory.get("session_id")
        if sess_id:
            return storage.get_session_meta_for_user(str(sess_id), user) is not None
        return False

    @router.get("/api/v1/sessions/{session_id}/memories")
    def list_session_memories(session_id: str) -> dict[str, Any]:
        session = get_session_or_404(storage, session_id)
        user = current_user()
        owned_project_ids = {p.id for p in storage.list_projects_for_user(user)}
        workspace = workspace_root / (session.workspace_path or session.id)
        contract = current_session_contract(storage, session, workspace) or {}
        memory_svc = GovernedMemoryService(storage)
        memories = memory_svc.recall_memories(
            MemoryRecallQuery(
                project_id=session.project_id,
                session_id=session.id,
                target_organism=contract.get("organism") or "human",
                target_assay=contract.get("modality"),
                target_condition=contract.get("comparison"),
            )
        )
        visible = [m.to_dict() for m in memories if _is_memory_visible_to_user(m.to_dict(), user, owned_project_ids)]
        return {"memories": visible}

    @router.get("/api/v1/projects/{project_id}/memories")
    def list_project_memories(project_id: str, include_global: bool = True) -> dict[str, Any]:
        user = current_user()
        if storage.get_project_for_user(project_id, user) is None:
            raise HTTPException(status_code=404, detail="Project not found")
        owned_project_ids = {p.id for p in storage.list_projects_for_user(user)}
        memories = storage.list_scientific_memories(project_id=project_id, include_global=include_global)
        visible = [m for m in memories if _is_memory_visible_to_user(m, user, owned_project_ids)]
        return {"memories": visible}

    @router.post("/api/v1/projects/{project_id}/memories")
    def create_project_memory(project_id: str, memory_data: CreateProjectMemoryRequest) -> dict[str, Any]:
        if storage.get_project_for_user(project_id, current_user()) is None:
            raise HTTPException(status_code=404, detail="Project not found")
        memory_svc = GovernedMemoryService(storage)
        memory = memory_svc.record_memory(
            statement=memory_data.statement,
            memory_type=MemoryType(memory_data.memory_type),
            source=memory_data.source,
            project_id=project_id,
            scope=MemoryScope.PROJECT,
            organism=memory_data.organism,
            assay=memory_data.assay,
            condition=memory_data.condition,
            generalizable=False,
            approved_by=None,
            metadata=memory_data.metadata,
        )
        return {"status": "ok", "memory": memory.to_dict()}

    @router.post("/api/v1/memories/{memory_id}/approve")
    def approve_scientific_memory(memory_id: str, payload: ApproveScientificMemoryRequest) -> dict[str, Any]:
        existing = storage.get_scientific_memory(memory_id)
        if existing is None:
            raise HTTPException(status_code=404, detail="Scientific memory not found")
        user = current_user()
        proj_id = existing.get("project_id")
        sess_id = existing.get("session_id")
        if proj_id:
            if storage.get_project_for_user(str(proj_id), user) is None:
                raise HTTPException(status_code=404, detail="Scientific memory not found")
        elif sess_id:
            if storage.get_session_meta_for_user(str(sess_id), user) is None:
                raise HTTPException(status_code=404, detail="Scientific memory not found")
        else:
            raise HTTPException(status_code=404, detail="Scientific memory not found")
        approver = user.display_name or user.username or user.id
        memory_svc = GovernedMemoryService(storage)
        updated = memory_svc.approve_memory(memory_id, approver, generalizable=payload.generalizable)
        if updated is None:
            raise HTTPException(status_code=404, detail="Scientific memory not found")
        return {"status": "ok", "memory": updated.to_dict()}

    @router.get("/api/v1/sessions/{session_id}/replays")
    def list_session_replays(session_id: str) -> dict[str, Any]:
        get_session_or_404(storage, session_id)
        replays = storage.list_replays_for_user(session_id, current_user())
        return {
            "replays": [
                {
                    "id": replay.share_id,
                    "replay_id": replay.id,
                    "session_id": replay.session_id,
                    "view_url": f"/replay/{replay.share_id}/view",
                    "created_at": replay.created_at,
                }
                for replay in replays
            ]
        }

    @router.post("/api/v1/sessions/{session_id}/replay", status_code=201)
    def create_replay(session_id: str) -> dict[str, Any]:
        session = get_session_or_404(storage, session_id, include_traces=True)
        replay = StoredReplay(
            id=f"replay-{uuid4().hex}",
            share_id=f"share-{uuid4().hex}",
            session_id=session_id,
            snapshot=replay_snapshot(session, storage),
        )
        storage.save_replay_for_user(replay, current_user())
        return {
            "id": replay.share_id,
            "replay_id": replay.id,
            "session_id": replay.session_id,
            "view_url": f"/replay/{replay.share_id}/view",
            "created_at": replay.created_at,
        }

    @router.delete("/api/v1/replays/{share_id}", status_code=204)
    def revoke_replay(share_id: str) -> Response:
        if not storage.revoke_replay_for_user(share_id, current_user()):
            raise HTTPException(status_code=404, detail="Replay not found")
        return Response(status_code=204)

    @router.get("/api/v1/replays/{share_id}")
    def get_replay(share_id: str) -> dict[str, Any]:
        replay = storage.get_replay(share_id)
        if replay is None:
            raise HTTPException(status_code=404, detail="Replay not found")
        return replay.to_dict()

    @router.get("/replay/{share_id}/view", response_class=HTMLResponse)
    def get_replay_view(share_id: str) -> HTMLResponse:
        replay = storage.get_replay(share_id)
        if replay is None:
            raise HTTPException(status_code=404, detail="Replay not found")
        return HTMLResponse(_render_replay_html(replay.to_dict()))

    return router
