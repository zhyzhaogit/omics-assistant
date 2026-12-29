"""Executable Research Protocols Hub routes."""

from __future__ import annotations

import hashlib
import json
import logging
import mimetypes
import shutil
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException

from omics_assistant.agent.events import AgentEvent
from omics_assistant.agent.failure_tracker import sanitize_failure_message
from services.fusion_api.app.artifact_helpers import (
    _ensure_workspace_dir,
    _reconcile_workspace_artifacts,
    _safe_artifact_file,
    _safe_workspace_write_file,
    _workspace_file_snapshot,
)
from services.fusion_api.app.governance_pipeline import (
    compute_file_sha256,
    ensure_session_contract,
    finalize_session_governance,
)
from services.fusion_api.app.input_protection import protect_run_inputs
from services.fusion_api.app.main_models import (
    ChatSession,
    EventRecord,
    RunRecord,
    StoredFile,
    StoredMessage,
)
from services.fusion_api.app.plan_sync import _apply_plan_event
from services.fusion_api.app.protocol_catalog import (
    PROTOCOL_CATALOG,
    seed_demo_cohort,
)
from services.fusion_api.app.protocol_catalog.catalog import validate_parameters
from services.fusion_api.app.protocol_catalog.execution import ProtocolExecutionUncertain, execute_stages
from services.fusion_api.app.routers.project_files import _project_shared_workspace
from services.fusion_api.app.schemas import ProtocolLaunchRequest  # noqa: TC001

if TYPE_CHECKING:
    import threading
    from collections.abc import Callable

    from services.fusion_api.app.deps import FusionAppDeps
    from services.fusion_api.app.run_manager import RunManager
    from services.fusion_api.app.storage import FusionStorage

_logger = logging.getLogger("biomni.fusion.protocols")


def _prepare_protocol_files(
    protocol_id: str,
    workspace: Path,
    session: ChatSession,
    shared_inputs: list[tuple[dict[str, Any], Path]],
    merged_params: dict[str, Any],
) -> None:
    if not shared_inputs:
        for rel_path, raw_bytes in seed_demo_cohort(protocol_id, workspace):
            session.files.append(
                StoredFile(
                    id=f"file-{uuid4().hex}",
                    name=Path(rel_path).name,
                    path=rel_path,
                    mime_type="text/csv",
                    size_bytes=len(raw_bytes),
                    sha256=hashlib.sha256(raw_bytes).hexdigest(),
                )
            )
    else:
        for rec, src in shared_inputs:
            rel_dest = f"uploads/{rec['name']}"
            dest = _safe_workspace_write_file(workspace, None, rel_dest)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
            # Bind the receipt to the actual copy, even if the source changed during copy.
            digest = compute_file_sha256(dest)
            if not dest.stat().st_size or digest != rec.get("sha256"):
                raise HTTPException(status_code=409, detail="The selected project file changed since upload")
            session.files.append(
                StoredFile(
                    id=f"file-{uuid4().hex}",
                    name=rec["name"],
                    path=rel_dest,
                    mime_type=rec.get("mime_type") or mimetypes.guess_type(rec["name"])[0] or "text/csv",
                    size_bytes=dest.stat().st_size,
                    sha256=digest,
                )
            )

    merged_params["matrix_path"] = session.files[0].path
    merged_params["metadata_path"] = session.files[-1].path
    (workspace / ".protocol_params.json").write_text(
        json.dumps(merged_params, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def build_protocols_router(
    *,
    storage: FusionStorage,
    run_manager: RunManager,
    artifact_workspace_root: Path,
    executor_client_factory: Callable[[], Any],
    settle_requested_cancellations: Callable[[ChatSession], None],
    deps: FusionAppDeps,
) -> APIRouter:
    router = APIRouter(tags=["workstation"])

    @router.get("/api/v1/protocols")
    def list_protocols() -> dict[str, Any]:
        deps.current_user()
        return {"protocols": PROTOCOL_CATALOG}

    @router.post("/api/v1/protocols/{protocol_id}/launch")
    def launch_protocol(protocol_id: str, request: ProtocolLaunchRequest) -> dict[str, Any]:
        user = deps.current_user()
        spec = next((p for p in PROTOCOL_CATALOG if p["id"] == protocol_id), None)
        if spec is None:
            raise HTTPException(status_code=404, detail=f"Protocol '{protocol_id}' not found")

        try:
            merged_params = validate_parameters(spec, request.parameters)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        for identifier in (request.project_id, request.matrix_project_file_id, request.metadata_project_file_id):
            if identifier is not None and (not identifier or identifier != identifier.strip()):
                raise HTTPException(status_code=422, detail="Invalid project or file identifier")

        demo = request.use_demo_cohort
        if demo and (request.matrix_project_file_id or request.metadata_project_file_id):
            raise HTTPException(status_code=422, detail="Select demo mode or project files exclusively")
        if not demo:
            if spec["modality"] not in {"bulk_rna_seq", "single_cell"} and request.metadata_project_file_id:
                raise HTTPException(status_code=422, detail="This protocol accepts one project file")
            if not request.matrix_project_file_id:
                raise HTTPException(
                    status_code=422, detail="A project data file or explicit demo selection is required"
                )
            if spec["modality"] in {"bulk_rna_seq", "single_cell"} and (
                not request.metadata_project_file_id
                or request.metadata_project_file_id == request.matrix_project_file_id
            ):
                raise HTTPException(status_code=422, detail="Separate count matrix and metadata files are required")

        executor_client = executor_client_factory()
        if executor_client is None:
            raise HTTPException(status_code=503, detail="Executor service is not configured")

        target_project_id = request.project_id
        if target_project_id:
            if storage.get_project_for_user(target_project_id, user) is None:
                raise HTTPException(status_code=404, detail="Project not found")
        else:
            owned_projects = storage.list_projects_for_user(user)
            target_project_id = owned_projects[0].id if owned_projects else "default"

        # Resolve and verify shared-drive inputs before creating the session so 404s leave no orphans
        shared_inputs: list[tuple[dict[str, Any], Path]] = []
        if not demo:
            shared_rel = _project_shared_workspace(user, target_project_id)
            for role, pf_id in (
                ("matrix", request.matrix_project_file_id),
                ("metadata", request.metadata_project_file_id),
            ):
                if not pf_id:
                    continue
                rec = storage.get_project_file_for_user(target_project_id, pf_id, user)
                if rec is None:
                    raise HTTPException(status_code=404, detail=f"Selected {role} project file not found")
                src = _safe_artifact_file(artifact_workspace_root, shared_rel, rec["path"])
                if not src.is_file():
                    raise HTTPException(status_code=404, detail=f"Selected {role} project file is missing on disk")
                if not src.stat().st_size or any(rec["name"] == other["name"] for other, _ in shared_inputs):
                    raise HTTPException(status_code=422, detail="Project files must be nonempty with distinct names")
                name = rec["name"]
                if (
                    Path(name).name != name
                    or "\\" in name
                    or name.startswith(".")
                    or Path(name).suffix.lower() not in {".csv", ".tsv", ".txt"}
                ):
                    raise HTTPException(status_code=422, detail="Protocol inputs must be tabular files")
                shared_inputs.append((rec, src))

        session_id = f"sess-{uuid4().hex}"
        title = (request.title or "").strip() or spec["title_zh"][:200]
        workspace_path = deps.workspace_path_for_session(
            user=user,
            project_id=target_project_id,
            session_id=session_id,
            requested_workspace_path=None,
        )
        session = ChatSession(
            id=session_id,
            project_id=target_project_id,
            owner_user_id=user.id,
            title=title,
            workspace_path=workspace_path,
        )
        saved = False
        try:
            workspace = _ensure_workspace_dir(artifact_workspace_root, workspace_path)
            if any(workspace.iterdir()):
                raise HTTPException(status_code=409, detail="Protocol workspace already in use")
            # Only this private staging directory is disposable. Publish its contents
            # atomically after all DB records exist, without touching shared originals.
            with TemporaryDirectory(dir=workspace.parent, prefix=".protocol-") as temp:
                staging = Path(temp)
                _prepare_protocol_files(protocol_id, staging, session, shared_inputs, merged_params)
                staging.chmod(0o750)
                storage.save_session_for_user(session, user)
                saved = True
                for stored in session.files:
                    storage.add_file_for_user(session_id, stored, kind="file", user_scope=user)
                source = "Synthetic demo" if demo else "Project files"
                prompt_summary = f"[Protocol: {spec['title_en']}] [{source}] Parameters: {json.dumps(merged_params, ensure_ascii=False)}"
                contract = ensure_session_contract(storage, session, prompt_summary)
                contract["modality"] = spec["modality"]
                if spec["modality"] in {"bulk_rna_seq", "single_cell"}:
                    contract["condition_col"] = merged_params["condition_col"]
                    if spec["modality"] == "bulk_rna_seq":
                        contract["contrast"] = [merged_params["test_level"], merged_params["ref_level"]]
                    else:
                        contract["subject_col"] = merged_params["donor_col"]
                contract["primary_question"] = f"{spec['title_zh']} ({spec['title_en']})"
                storage.save_research_contract(session_id, contract)

                run_id = f"run-{uuid4().hex}"
                workspace_before = _workspace_file_snapshot(
                    artifact_workspace_root, replace(session, workspace_path=str(staging))
                )
                storage.create_run(
                    RunRecord(
                        id=run_id,
                        session_id=session_id,
                        status="running",
                        metadata={
                            "protocol_id": protocol_id,
                            "parameters": merged_params,
                            "use_demo_cohort": demo,
                            "workspace_snapshot": workspace_before,
                            "execution_mode": "run",
                        },
                    ),
                    workspace_root=artifact_workspace_root,
                )
                storage.add_message(session_id, StoredMessage(role="user", content=prompt_summary, run_id=run_id))
                try:
                    staging.replace(workspace)
                except OSError:
                    storage.complete_run(
                        session_id, run_id, status="failed", error_summary="Workspace publication failed"
                    )
                    raise
        except Exception as exc:
            if saved:
                storage.delete_session_for_user(session_id, user)
            if isinstance(exc, HTTPException):
                raise
            _logger.warning("Protocol %s setup failed: %s", protocol_id, sanitize_failure_message(str(exc))[:500])
            raise HTTPException(status_code=503, detail="Unable to prepare protocol session") from exc

        def _emit(event: AgentEvent) -> None:
            event.session_id = session_id
            event.run_id = run_id
            _apply_plan_event(storage, session_id, event)
            storage.append_next_event(EventRecord.from_event(session_id, run_id, event))
            run_manager.notify(run_id)

        inputs = [item.to_dict() for item in session.files]
        receipt = {
            "run_id": run_id,
            "session_id": session_id,
            "protocol_id": protocol_id,
            "parameters": merged_params,
            "inputs": inputs,
            "environment": {},
            "stages": [],
        }

        def _cancel_pending() -> bool:
            return deps.has_cancellation_request(storage, session_id, run_id)

        def _finish(content: str, *, ok: bool) -> None:
            outcome = AgentEvent(
                type="final_answer" if ok else "error",
                session_id=session_id,
                run_id=run_id,
                content=content,
                metadata={} if ok else {"error_code": "protocol_failed"},
            )
            done = AgentEvent(type="done", session_id=session_id, run_id=run_id, metadata={"ok": ok})
            _apply_plan_event(storage, session_id, done)
            storage.complete_run(
                session_id,
                run_id,
                status="completed" if ok else "failed",
                assistant_message=StoredMessage(role="assistant", content=content) if ok else None,
                error_summary=None if ok else content,
                terminal_events=tuple(EventRecord.from_event(session_id, run_id, event) for event in (outcome, done)),
            )
            run_manager.notify(run_id)

        def _fail(exc: Exception) -> None:
            message = sanitize_failure_message(str(exc))[:500] or "Protocol failed"
            _logger.warning("Protocol %s run %s failed: %s", protocol_id, run_id, message)
            _finish(message, ok=False)

        def _settle_pending() -> None:
            if _cancel_pending() and storage.get_run_status(session_id, run_id) == "running":
                settle_requested_cancellations(session)

        def _execute_protocol(cancel_event: threading.Event) -> None:
            def is_cancelled() -> bool:
                with run_manager.cancel_guard(run_id):
                    return cancel_event.is_set() or _cancel_pending()

            def emit_stage(event: AgentEvent) -> None:
                with run_manager.cancel_guard(run_id):
                    if not cancel_event.is_set():
                        _emit(event)

            interrupted = False
            try:
                stage_failed = True
                try:
                    protect_run_inputs(storage, session, workspace, run_id, inputs)
                    summaries = execute_stages(
                        spec,
                        receipt,
                        session=session,
                        workspace=workspace,
                        executor=executor_client,
                        is_cancelled=is_cancelled,
                        emit=emit_stage,
                    )
                    stage_failed = False
                except ProtocolExecutionUncertain as exc:
                    interrupted = True
                    with run_manager.cancel_guard(run_id):
                        if not _cancel_pending():
                            _emit(
                                AgentEvent(
                                    type="trace",
                                    content=str(exc),
                                    metadata={
                                        "phase": "cancellation_requested",
                                        "cancelled_by": "protocol_interruption",
                                        "execution_uncertain": True,
                                    },
                                )
                            )
                    return
                finally:
                    storage.save_run_snapshot(session_id, run_id, key="protocol_execution", snapshot=receipt)
                    run_manager.notify(run_id)
                    if not interrupted and not is_cancelled():
                        try:
                            _reconcile_workspace_artifacts(
                                storage, session, artifact_workspace_root, workspace_before, run_id=run_id
                            )
                        except Exception:
                            if not stage_failed:
                                raise
                            _logger.warning("Could not archive partial outputs for failed protocol %s", run_id)
                if is_cancelled():
                    return
                evidence = finalize_session_governance(
                    storage,
                    session_id,
                    workspace_dir=workspace,
                    run_id=run_id,
                    input_context={"inputs": inputs, "contract": contract, "confirmed_design": None},
                )
                if not evidence or not evidence.get("report") or not evidence.get("artifacts"):
                    raise ValueError("Protocol evidence or archived outputs are missing")
                with run_manager.cancel_guard(run_id):
                    if cancel_event.is_set() or _cancel_pending():
                        return
                    storage.save_run_snapshot(session_id, run_id, key="governance", snapshot=evidence)
                rejected = [
                    check["check_name"]
                    for check in evidence["validation_results"]
                    if check.get("severity") == "HARD_FAIL" and check.get("passed") is False
                ]
                if rejected:
                    raise ValueError("Protocol validation failed: " + ", ".join(rejected))
                artifacts = [f"- `{item['name']}`" for item in evidence["artifacts"]]
                summary = "\n".join(
                    [
                        f"### {spec['title_zh']} ({source})",
                        "",
                        spec["summary_zh"],
                        "",
                        "#### 阶段执行记录 (Stage Execution Ledger)",
                        *summaries,
                        "",
                        "#### 归档可复现产物 (Archived Deliverables)",
                        *artifacts,
                    ]
                )
            except Exception as exc:
                with run_manager.cancel_guard(run_id):
                    if interrupted or cancel_event.is_set() or _cancel_pending():
                        return
                    _fail(exc)
            else:
                with run_manager.cancel_guard(run_id):
                    if cancel_event.is_set() or _cancel_pending():
                        return
                    _finish(summary, ok=True)
            finally:
                _settle_pending()

        try:
            managed = run_manager.start_run(session_id, run_id, _execute_protocol)
        except Exception as exc:
            with run_manager.cancel_guard(run_id):
                storage.save_run_snapshot(session_id, run_id, key="protocol_execution", snapshot=receipt)
                if not _cancel_pending():
                    _fail(exc)
            _settle_pending()
        else:
            if request.run_synchronously and managed.thread is not None:
                managed.thread.join(timeout=180)

        final_run = storage.get_run(session_id, run_id)
        return {
            "protocol_id": protocol_id,
            "project_id": target_project_id,
            "session_id": session_id,
            "run_id": run_id,
            "status": final_run.status if final_run else "running",
        }

    return router
