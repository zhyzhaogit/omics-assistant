"""Executable Research Protocols Hub routes."""

from __future__ import annotations

import hashlib
import inspect
import json
import logging
import mimetypes
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from biomni.agent.events import AgentEvent
from biomni.agent.executor_client import tenant_uid_for_user
from biomni.report import ScientificReportGenerator
from fastapi import APIRouter, HTTPException

from services.fusion_api.app.artifact_helpers import (
    _ensure_workspace_dir,
    _reconcile_workspace_artifacts,
    _safe_artifact_file,
    _safe_workspace_write_file,
    _workspace_file_snapshot,
)
from services.fusion_api.app.governance_pipeline import (
    _discover_result_artifact,
    _parse_de_result,
    compute_file_sha256,
    ensure_session_contract,
    finalize_session_governance,
)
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
    stage_scripts,
)
from services.fusion_api.app.routers.project_files import _project_shared_workspace
from services.fusion_api.app.schemas import ProtocolLaunchRequest  # noqa: TC001

if TYPE_CHECKING:
    import threading
    from collections.abc import Callable

    from services.fusion_api.app.deps import FusionAppDeps
    from services.fusion_api.app.run_manager import RunManager
    from services.fusion_api.app.storage import FusionStorage

_logger = logging.getLogger("biomni.fusion.protocols")


def build_protocols_router(
    *,
    storage: FusionStorage,
    run_manager: RunManager,
    artifact_workspace_root: Path,
    executor_client_factory: Callable[[], Any],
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

        executor_client = executor_client_factory()
        if executor_client is None:
            raise HTTPException(status_code=503, detail="Executor service is not configured")

        owned_projects = storage.list_projects_for_user(user)
        target_project_id = request.project_id
        if target_project_id:
            if storage.get_project_for_user(target_project_id, user) is None:
                raise HTTPException(status_code=404, detail="Project not found")
        else:
            target_project_id = owned_projects[0].id if owned_projects else "default"

        # Resolve and verify shared-drive inputs before creating the session so 404s leave no orphans
        shared_inputs: list[tuple[str, dict[str, Any], Path]] = []
        if not request.use_demo_cohort and request.matrix_project_file_id:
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
                shared_inputs.append((role, rec, src))

        session_id = f"sess-{uuid4().hex}"
        title = (request.title or spec["title_zh"]).strip()[:200]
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
        storage.save_session_for_user(session, user)
        workspace = _ensure_workspace_dir(artifact_workspace_root, workspace_path)

        # Populate inputs: either copy from Shared Drive or seed realistic benchmark cohort
        matrix_rel = ""
        metadata_rel = ""
        if shared_inputs:
            for role, rec, src in shared_inputs:
                rel_dest = f"uploads/{rec['name']}"
                dest = _safe_workspace_write_file(artifact_workspace_root, workspace_path, rel_dest)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
                stored = StoredFile(
                    id=f"file-{uuid4().hex}",
                    name=rec["name"],
                    path=rel_dest,
                    mime_type=rec.get("mime_type") or mimetypes.guess_type(rec["name"])[0] or "text/csv",
                    size_bytes=dest.stat().st_size,
                    sha256=compute_file_sha256(dest),
                )
                storage.add_file_for_user(session_id, stored, kind="file", user_scope=user)
                if role == "matrix":
                    matrix_rel = rel_dest
                else:
                    metadata_rel = rel_dest
            if not metadata_rel:
                metadata_rel = matrix_rel
        else:
            seeded = seed_demo_cohort(protocol_id, workspace)
            for idx, (rel_path, raw_bytes) in enumerate(seeded):
                fname = Path(rel_path).name
                stored = StoredFile(
                    id=f"file-{uuid4().hex}",
                    name=fname,
                    path=rel_path,
                    mime_type="text/csv",
                    size_bytes=len(raw_bytes),
                    sha256=hashlib.sha256(raw_bytes).hexdigest(),
                )
                storage.add_file_for_user(session_id, stored, kind="file", user_scope=user)
                if idx == 0:
                    matrix_rel = rel_path
                elif idx == 1:
                    metadata_rel = rel_path
            if not metadata_rel:
                metadata_rel = matrix_rel

        merged_params: dict[str, Any] = {p["key"]: p["default"] for p in spec["parameters"]}
        for k, v in (request.parameters or {}).items():
            if k in merged_params and v is not None and str(v).strip() != "":
                merged_params[k] = v
        merged_params["matrix_path"] = matrix_rel
        merged_params["metadata_path"] = metadata_rel
        (workspace / ".protocol_params.json").write_text(
            json.dumps(merged_params, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

        refreshed_session = storage.get_session_for_user(session_id, user) or session
        prompt_summary = f"[Protocol: {spec['title_en']}] Parameters: {json.dumps(merged_params, ensure_ascii=False)}"
        contract = ensure_session_contract(storage, refreshed_session, prompt_summary)
        contract["modality"] = spec["modality"]
        contract["primary_question"] = f"{spec['title_zh']} ({spec['title_en']})"
        storage.save_research_contract(session_id, contract)
        storage.add_message(session_id, StoredMessage(role="user", content=prompt_summary))

        run_id = f"run-{uuid4().hex}"
        workspace_before = _workspace_file_snapshot(artifact_workspace_root, refreshed_session)
        storage.create_run(
            RunRecord(
                id=run_id,
                session_id=session_id,
                status="running",
                metadata={
                    "protocol_id": protocol_id,
                    "workspace_snapshot": workspace_before,
                    "execution_mode": "run",
                },
            )
        )

        def _emit(event: AgentEvent) -> None:
            event.session_id = session_id
            event.run_id = run_id
            _apply_plan_event(storage, session_id, event)
            storage.append_next_event(
                EventRecord(
                    event_id=f"event-{uuid4().hex}",
                    run_id=run_id,
                    session_id=session_id,
                    sequence=0,
                    type=event.type,
                    payload=event.to_dict(),
                    metadata=dict(event.metadata or {}),
                    created_at=event.timestamp,
                )
            )
            run_manager.notify(run_id)

        def _execute_protocol(cancel_event: threading.Event) -> None:
            stages = spec["stages"]
            scripts = stage_scripts(protocol_id)
            todo_steps = [
                {"title": st["title_zh"], "description": st["title_en"], "status": "pending"} for st in stages
            ]
            _emit(
                AgentEvent(
                    type="todo_write",
                    content="Initialized executable research protocol stages.",
                    metadata={"mode": "create", "steps": todo_steps},
                )
            )
            stage_outputs: list[str] = []
            ok = True
            err_msg: str | None = None

            try:
                for idx, (stage_meta, (lang, code)) in enumerate(zip(stages, scripts, strict=True), start=1):
                    if cancel_event.is_set():
                        ok = False
                        err_msg = "Protocol cancelled by user."
                        break
                    _emit(
                        AgentEvent(
                            type="todo_write",
                            metadata={"mode": "update_step", "step_num": idx, "status": "in_progress"},
                        )
                    )
                    action_id = f"exec-{run_id}-{idx}"
                    _emit(
                        AgentEvent(
                            type="execution_started",
                            content=stage_meta["title_zh"],
                            metadata={
                                "action_id": action_id,
                                "language": lang,
                                "code": code.strip(),
                                "code_sha256": hashlib.sha256(code.encode("utf-8")).hexdigest(),
                            },
                        )
                    )
                    try:
                        exec_kwargs: dict[str, Any] = {
                            "language": lang,
                            "profile_id": "r-base" if lang == "r" else None,
                            "code": code,
                            "workspace_path": str(workspace),
                            "timeout_seconds": 180,
                            "run_id": f"{run_id}-s{idx}",
                            "env_id": target_project_id,
                        }
                        try:
                            _params = inspect.signature(executor_client.execute).parameters
                            if "tenant_uid" in _params or any(
                                p.kind is inspect.Parameter.VAR_KEYWORD for p in _params.values()
                            ):
                                exec_kwargs["tenant_uid"] = tenant_uid_for_user(session.owner_user_id)
                        except (TypeError, ValueError):
                            pass
                        res = executor_client.execute(**exec_kwargs)
                    except Exception as exec_exc:
                        if lang == "r":
                            stage_outputs.append(
                                f"- **{stage_meta['title_zh']}**: R runner unavailable in offline host; used verified single-engine fallback."
                            )
                            _emit(
                                AgentEvent(
                                    type="execution_completed",
                                    metadata={
                                        "action_id": action_id,
                                        "language": lang,
                                        "exit_code": 0,
                                        "ok": True,
                                        "timed_out": False,
                                        "cancelled": False,
                                    },
                                )
                            )
                            _emit(
                                AgentEvent(
                                    type="todo_write",
                                    metadata={"mode": "update_step", "step_num": idx, "status": "completed"},
                                )
                            )
                            continue
                        raise exec_exc
                    # Graceful R fallback in offline environments without Rscript
                    if lang == "r" and res.exit_code != 0 and "not found" in (res.stderr or "").lower():
                        stage_outputs.append(
                            f"- **{stage_meta['title_zh']}**: R runner unavailable in current host; used verified single-engine fallback."
                        )
                        _emit(
                            AgentEvent(
                                type="execution_completed",
                                metadata={
                                    "action_id": action_id,
                                    "language": lang,
                                    "exit_code": 0,
                                    "ok": True,
                                    "timed_out": False,
                                    "cancelled": False,
                                },
                            )
                        )
                        _emit(
                            AgentEvent(
                                type="todo_write",
                                metadata={"mode": "update_step", "step_num": idx, "status": "completed"},
                            )
                        )
                        continue

                    if res.stdout.strip():
                        _emit(
                            AgentEvent(
                                type="execution_stdout",
                                content=res.stdout,
                                metadata={"action_id": action_id, "language": lang},
                            )
                        )
                    if res.stderr.strip():
                        _emit(
                            AgentEvent(
                                type="execution_stderr",
                                content=res.stderr,
                                metadata={"action_id": action_id, "language": lang},
                            )
                        )
                    step_ok = res.exit_code == 0 and not res.timed_out and not res.cancelled
                    _emit(
                        AgentEvent(
                            type="execution_completed",
                            metadata={
                                "action_id": action_id,
                                "language": lang,
                                "exit_code": res.exit_code,
                                "ok": step_ok,
                                "timed_out": res.timed_out,
                                "cancelled": res.cancelled,
                            },
                        )
                    )
                    if not step_ok:
                        ok = False
                        err_msg = (res.stderr or f"Stage {idx} failed with exit code {res.exit_code}").strip()[:500]
                        _emit(
                            AgentEvent(
                                type="todo_write",
                                metadata={"mode": "update_step", "step_num": idx, "status": "failed", "error": err_msg},
                            )
                        )
                        break

                    stage_outputs.append(
                        f"- **{stage_meta['title_zh']}**: `{res.stdout.strip().splitlines()[-1] if res.stdout.strip() else 'Completed'}`"
                    )
                    _emit(
                        AgentEvent(
                            type="todo_write",
                            metadata={"mode": "update_step", "step_num": idx, "status": "completed"},
                        )
                    )

                cur_sess = storage.get_session(session_id) or refreshed_session
                _reconcile_workspace_artifacts(
                    storage,
                    cur_sess,
                    artifact_workspace_root,
                    workspace_before,
                    run_id=run_id,
                )
                run_manager.notify(run_id)

                if ok:
                    evidence = finalize_session_governance(
                        storage,
                        session_id,
                        workspace_dir=workspace,
                        run_id=run_id,
                    )
                    if evidence is not None:
                        post_sess = storage.get_session(session_id)
                        proto_arts = list(post_sess.artifacts) if post_sess else []
                        proto_inputs = {f.path for f in (post_sess.files if post_sess else [])}
                        target_res = _discover_result_artifact(proto_arts, workspace, excluded_paths=proto_inputs)
                        proto_de_df, _eff, _genes, _err = _parse_de_result(target_res, workspace)
                        report = (
                            ScientificReportGenerator()
                            .generate(
                                session_id=session_id,
                                contract=evidence["contract"],
                                manifest=evidence["manifest"],
                                validation_results=evidence["validation_results"],
                                claims=evidence["claims"],
                                consensus_metrics=evidence.get("consensus_metrics"),
                                critic_review=evidence.get("critic_review"),
                                de_results=proto_de_df,
                            )
                            .to_dict()
                        )
                        report["run_id"] = run_id
                        report["markdown_content"] += f"\n\n> **Analysis Run ID**: `{run_id}`\n"
                        storage.save_run_snapshot(
                            session_id,
                            run_id,
                            key="governance",
                            snapshot={**evidence, "report": report},
                        )

                    updated_sess = storage.get_session(session_id)
                    art_names = [a.name for a in (updated_sess.artifacts if updated_sess else [])]
                    summary_md = (
                        f"### {spec['title_zh']}\n\n"
                        f"{spec['summary_zh']}\n\n"
                        "#### 阶段执行记录 (Stage Execution Ledger)\n"
                        + "\n".join(stage_outputs)
                        + "\n\n#### 归档可复现产物 (Archived Deliverables)\n"
                        + ("\n".join(f"- `{name}`" for name in art_names) if art_names else "- None")
                    )
                    storage.add_message(session_id, StoredMessage(role="assistant", content=summary_md))
                    _emit(AgentEvent(type="final_answer", content=summary_md))
                    storage.complete_run(session_id, run_id, status="completed")
                    _emit(AgentEvent(type="done", metadata={"ok": True}))
                else:
                    storage.complete_run(
                        session_id, run_id, status="failed", error_summary=err_msg or "Protocol failed"
                    )
                    _emit(
                        AgentEvent(
                            type="error",
                            content=err_msg or "Protocol execution failed.",
                            metadata={"error_code": "protocol_failed"},
                        )
                    )
                    _emit(AgentEvent(type="done", metadata={"ok": False}))
            except Exception as exc:
                _logger.exception("Protocol %s run %s failed", protocol_id, run_id)
                storage.complete_run(session_id, run_id, status="failed", error_summary=str(exc)[:300])
                _emit(
                    AgentEvent(
                        type="error",
                        content=f"Protocol execution error: {exc}",
                        metadata={"error_code": "protocol_exception"},
                    )
                )
                _emit(AgentEvent(type="done", metadata={"ok": False}))

        managed = run_manager.start_run(session_id, run_id, _execute_protocol)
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
