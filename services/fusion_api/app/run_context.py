"""Bind an immutable set of inputs and assemble the per-run runtime context."""

from __future__ import annotations

import json
import logging
from hashlib import sha256
from typing import TYPE_CHECKING, Any

from omics_assistant.agent.executor_client import retry_workspace_path, tenant_uid_for_user
from omics_assistant.governance.contract import StudyDesign
from omics_assistant.memory import GovernedMemoryService, MemoryRecallQuery
from services.skill_catalog import enabled_builtin_skill_ids

if TYPE_CHECKING:
    from pathlib import Path

    from omics_assistant.model_profiles import ModelProfile
    from services.fusion_api.app.deps import FusionAppDeps
    from services.fusion_api.app.main_models import ChatSession, RunRecord, StoredFile, StoredMessage
    from services.fusion_api.app.schemas import ChatMessageRequest
    from services.fusion_api.app.storage import FusionStorage

_logger = logging.getLogger(__name__)


def history_digests(messages: list[StoredMessage]) -> list[str]:
    """Digest at index i covers messages[:i] in the stored JSON array format."""
    prefix = sha256(b"[")
    digests = []
    for index, message in enumerate(messages):
        closed = prefix.copy()
        closed.update(b"]")
        digests.append(closed.hexdigest())
        if index:
            prefix.update(b", ")
        prefix.update(json.dumps([message.role, message.content], ensure_ascii=False).encode())
    prefix.update(b"]")
    digests.append(prefix.hexdigest())
    return digests


def verify_execution_inputs(deps: FusionAppDeps, workspace_root: Path, session: ChatSession, run: RunRecord) -> None:
    """Check the bytes the executor will actually read, including isolated retries."""
    context = run.metadata.get("input_context")
    if context is None:
        return
    workspace = session.workspace_path or session.id
    if run.metadata.get("retry_run_id"):
        workspace = str(retry_workspace_path(workspace, run.id))
    for item in context["inputs"]:
        path = deps.safe_artifact_file(workspace_root, workspace, item["path"])
        if not item.get("sha256") or deps.compute_file_sha256(path) != item["sha256"]:
            raise ValueError("Run input is missing or has changed.")


def freeze_run_inputs(
    storage: FusionStorage,
    deps: FusionAppDeps,
    *,
    workspace_root: Path,
    workspace: Path,
    session: ChatSession,
    run_id: str,
    bound_inputs: tuple[StoredFile, ...],
    request_inputs: list[StoredFile],
    contract: dict[str, Any],
    confirmed_design: dict[str, Any] | None,
    prior_context: dict[str, Any] | None,
) -> dict[str, Any]:
    """Hash each registration once at admission. Completion independently verifies the bytes."""
    prepared = (confirmed_design or {}).get("design_input_hashes", {})
    bound = {(item.id, item.path) for item in bound_inputs}
    available = {}
    for item in session.files:
        if (item.id, item.path) not in bound:
            # The registration is a snapshot. Unbound drafts may change during admission.
            available[item.id] = item.to_dict()
            continue
        path = deps.safe_artifact_file(workspace_root, session.workspace_path or session.id, item.path)
        digest = prepared.get(item.id) or deps.compute_file_sha256(path)
        if item.path.startswith(".artifacts/") and (not digest or digest != item.sha256):
            raise ValueError("The referenced result changed while starting this run.")
        if item.sha256 and item.sha256 != digest and (request_inputs or prior_context is None):
            raise ValueError("An uploaded input changed. Upload it again before analysis.")
        # Metadata-only registrations can predate the workspace bytes.
        size = path.stat().st_size if digest else item.size_bytes
        available[item.id] = {**item.to_dict(), "sha256": digest, "size_bytes": size}

    run_contract = dict(contract)
    design = None
    if confirmed_design is not None:
        design = {key: value for key, value in confirmed_design.items() if key != "design_confirmed_by"}
    invalidated = False
    if prior_context is not None:
        # A follow-up is scoped to the last input set, even after unrelated uploads.
        inputs = []
        for previous in prior_context.get("inputs") or []:
            current = available.get(previous.get("id"))
            if not current or current["path"] != previous.get("path") or not current["sha256"]:
                invalidated = True
                continue
            inputs.append(current)
            if current["sha256"] != previous.get("sha256"):
                invalidated = True
        run_contract = dict(prior_context.get("contract") or contract)
        if invalidated:
            run_contract["comparison"] = "unspecified"
        else:
            design = prior_context.get("confirmed_design")
    else:
        inputs = [available[item.id] for item in request_inputs] if request_inputs else list(available.values())
        if request_inputs and design is None:
            # A newly attached dataset cannot inherit confirmed roles from an earlier one.
            for key in (
                *StudyDesign.model_fields,
                "design_input_hashes",
                "design_input_paths",
                "design_confirmed_at",
                "design_confirmed_by",
            ):
                if key not in ("modality", "organism"):
                    run_contract.pop(key, None)
            run_contract["comparison"] = "unspecified"

    admission_context = None
    if request_inputs or prior_context is not None:
        admission_context = {"contract": run_contract, "confirmed_design": design, "inputs": inputs}
    admission = deps.finalize_session_governance(
        storage,
        session.id,
        workspace_dir=workspace,
        run_id=run_id,
        input_hashes={item["id"]: item["sha256"] for item in inputs},
        input_context=admission_context,
        persist=storage.latest_report_run(session.id) is None,
    )
    current_design = admission["confirmed_design"]
    comparison = "unspecified"
    if current_design:
        comparison = f"{current_design['contrast'][0]}_vs_{current_design['contrast'][1]}"
    snapshot = {
        "contract": {**run_contract, "comparison": comparison},
        "confirmed_design": current_design,
        "inputs": inputs,
        "available_inputs": list(available.values()),
        "validation_context_invalidated": invalidated,
        "manifest": admission["manifest"],
        "validation_results": admission["validation_results"],
    }
    storage.save_run_snapshot(session.id, run_id, key="input_context", snapshot=snapshot)
    return snapshot


def _recall_memories(storage: FusionStorage, session: ChatSession, contract: dict[str, Any]) -> list[dict[str, Any]]:
    assay = contract.get("modality")
    memories = GovernedMemoryService(storage).recall_memories(
        MemoryRecallQuery(
            project_id=session.project_id,
            session_id=session.id,
            target_organism=contract.get("organism") or "unspecified",
            target_assay=assay if assay and assay != "unspecified" else None,
            target_condition=contract.get("comparison"),
            approved_only=True,
            limit=8,
        )
    )
    visible = []
    keys = ("memory_id", "memory_type", "statement", "confidence", "organism", "assay", "condition", "approved_by")
    owned_projects = {}
    for memory in memories:
        item = memory.to_dict()
        project_id, session_id = item.get("project_id"), item.get("session_id")
        if project_id:
            if project_id not in owned_projects:
                owned_projects[project_id] = storage.get_project_for_user(str(project_id), session.owner_user_id)
            if owned_projects[project_id] is None:
                continue
        elif not session_id or storage.get_session_meta_for_user(str(session_id), session.owner_user_id) is None:
            continue
        visible.append({key: item.get(key) for key in keys})
    return visible


def build_task_context(
    storage: FusionStorage,
    session: ChatSession,
    request: ChatMessageRequest,
    input_context: dict[str, Any],
    model_profile: ModelProfile | None,
    *,
    builtin_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Use only the session owner's preferences and enabled skills."""
    owner = session.owner_user_id
    preferences = storage.get_user_preferences(owner)
    overrides = storage.get_user_skill_overrides(owner)
    user_skills = storage.list_user_skills(owner)
    requested = list(dict.fromkeys(sid.strip() for sid in request.selected_skills))
    bindings = {
        sid: request.selected_custom_skill_ids[sid] for sid in requested if sid in request.selected_custom_skill_ids
    }
    custom_skills = [
        {
            "id": f"custom:{item['slug']}",
            "name": item["name"],
            "description": item["description"],
            "content": item["content"],
        }
        for item in user_skills
        if item.get("enabled")
        and item["content"].strip()
        and bindings.get(f"custom:{item['slug']}", item["id"]) == item["id"]
    ]
    disabled = {sid for sid, active in overrides.items() if not active}
    disabled.update(f"custom:{item['slug']}" for item in user_skills if not item.get("enabled"))
    enabled = {skill["id"] for skill in custom_skills}
    if any(sid and not sid.startswith("custom:") for sid in requested):
        enabled.update(enabled_builtin_skill_ids(overrides) if builtin_ids is None else builtin_ids - disabled)
    invalid = []
    for sid in requested:
        if sid not in enabled:
            reason = "disabled" if sid in disabled else "unavailable"
            invalid.append({"id": sid, "reason": reason if sid else "empty_id"})
    contract = input_context["contract"]
    try:
        memories = _recall_memories(storage, session, contract)
    except Exception:
        _logger.exception("Unable to recall approved memories for session %s", session.id)
        memories = []
    context = {
        "project_id": session.project_id,
        "env_id": session.project_id,
        "tenant_uid": tenant_uid_for_user(owner),
        "modality_hint": contract.get("modality", "unspecified"),
        "comparison_hint": contract["comparison"],
        "hint_source": "keyword_hint_not_confirmed_design",
        "confirmed_design": input_context["confirmed_design"],
        "inputs": input_context["inputs"],
        "input_validation": input_context["validation_results"],
        "execution_mode": request.execution_mode,
        "user_preferences": {
            "preferred_language": preferences.get("preferred_language", "auto"),
            "plot_format": preferences.get("plot_format", "png"),
        },
        "custom_instructions": [
            {"title": item["title"], "content": item["content"]}
            for item in storage.list_custom_instructions(owner)
            if item.get("enabled")
        ],
        "disabled_builtin_skill_ids": sorted(sid for sid, active in overrides.items() if not active),
        "custom_skills": custom_skills,
        "skill_selection_explicit": bool(requested),
        "invalid_selected_skills": invalid,
        "selected_skill_ids": [sid for sid in requested if sid in enabled],
        "recalled_memories": memories,
    }
    if model_profile is not None:
        context.update(model_profile_id=model_profile.id, model_profile_model=model_profile.model)
    return context
