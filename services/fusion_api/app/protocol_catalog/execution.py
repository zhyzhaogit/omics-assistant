"""Execute the catalog scripts and collect evidence for a single protocol run."""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING, Any

from omics_assistant.agent.events import AgentEvent
from omics_assistant.agent.executor_client import tenant_uid_for_user
from omics_assistant.agent.failure_tracker import sanitize_failure_message
from services.fusion_api.app.protocol_catalog import stage_scripts

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from omics_assistant.agent.executor_client import ExecutorClient
    from services.fusion_api.app.main_models import ChatSession

# Paths are relative to a freshly created session. Screens with zero hits do not
# produce a structure drawing or similarity table.
_STAGE_OUTPUTS = {
    "dual_engine_consensus_deg": (
        ("results/sample_qc.csv", "results/py_de_results.csv"),
        ("results/r_de_results.csv",),
        ("consensus_de_results.csv", "consensus_metrics.json", "results/consensus_volcano.png"),
    ),
    "scanpy_scrna_qc_annotation": (
        ("results/scrna_filtered_obs.csv", "results/scrna_filtered_counts.csv"),
        ("results/scrna_pseudobulk_de_results.csv", "results/scrna_embedding_qc.png"),
    ),
    "clinical_survival_cox_km": (
        ("results/cohort_baseline_summary.csv",),
        ("results/cox_hazard_ratios.csv", "results/kaplan_meier_forest.png"),
    ),
    "target_chembl_rdkit_screening": (("results/compound_screen_results.csv",), ()),
}


def protocol_stage_run_ids(protocol_id: str, run_id: str) -> tuple[str, ...]:
    """Exact executor identities used for dispatch and cancellation, including before admission."""
    return tuple(f"{run_id}-s{index}" for index in range(1, len(_STAGE_OUTPUTS[protocol_id]) + 1))


def _collect_versions(stdout: str, language: str, environment: dict[str, Any]) -> str:
    """Only accept the version footer appended to each successful catalog script."""
    text, _, footer = stdout.rstrip().rpartition("\n")
    if not footer.startswith("OMICS_VERSIONS="):
        return stdout
    observed = json.loads(footer.removeprefix("OMICS_VERSIONS="))
    version = observed[language]
    if not isinstance(version, str) or environment.setdefault(language, version) != version:
        raise ValueError("Interpreter changed during protocol execution")
    for package, value in observed.get("packages", {}).items():
        if not isinstance(value, str) or environment.setdefault("packages", {}).setdefault(package, value) != value:
            raise ValueError("Package version changed during protocol execution")
    return text


def execute_stages(
    spec: dict[str, Any],
    receipt: dict[str, Any],
    *,
    session: ChatSession,
    workspace: Path,
    executor: ExecutorClient,
    is_cancelled: Callable[[], bool],
    emit: Callable[[AgentEvent], None],
) -> list[str]:
    """Fill the receipt in execution order, retaining failed stages for diagnosis."""
    protocol_id = spec["id"]
    run_id = receipt["run_id"]
    stages = spec["stages"]
    scripts = stage_scripts(protocol_id)
    outputs = _STAGE_OUTPUTS[protocol_id]
    stage_ids = protocol_stage_run_ids(protocol_id, run_id)
    if is_cancelled():
        raise RuntimeError("Protocol cancelled by user.")
    steps = [{"title": stage["title_zh"], "description": stage["title_en"], "status": "pending"} for stage in stages]
    emit(
        AgentEvent(
            type="todo_write", content="Initialized protocol stages.", metadata={"mode": "create", "steps": steps}
        )
    )
    summaries = []
    for index, (stage, (language, code), required) in enumerate(zip(stages, scripts, outputs, strict=True), 1):
        if is_cancelled():
            raise RuntimeError("Protocol cancelled by user.")
        update = {"mode": "update_step", "step_num": index}
        emit(AgentEvent(type="todo_write", metadata={**update, "status": "in_progress"}))
        action = {"action_id": f"exec-{run_id}-{index}", "language": language}
        source = {**action, "code": code, "code_sha256": hashlib.sha256(code.encode()).hexdigest()}
        result = {**action, "ok": False}
        try:
            emit(AgentEvent(type="execution_started", content=stage["title_zh"], metadata=source))
            if is_cancelled():
                raise RuntimeError("Protocol cancelled by user.")
            response = executor.execute(
                language=language,
                profile_id="r-base" if language == "r" else None,
                code=code,
                workspace_path=str(workspace),
                timeout_seconds=180,
                run_id=stage_ids[index - 1],
                env_id=session.project_id,
                tenant_uid=tenant_uid_for_user(session.owner_user_id),
            )
            result.update(exit_code=response.exit_code, timed_out=response.timed_out, cancelled=response.cancelled)
            if is_cancelled() or response.cancelled:
                raise RuntimeError("Protocol cancelled by user.")
            stdout = response.stdout
            exited_cleanly = type(response.exit_code) is int and response.exit_code == 0
            if not response.timed_out and exited_cleanly:
                stdout = _collect_versions(stdout, language, receipt["environment"])
            if stdout.strip():
                emit(AgentEvent(type="execution_stdout", content=stdout, metadata=action))
            if response.stderr.strip():
                emit(AgentEvent(type="execution_stderr", content=response.stderr, metadata=action))
            if response.timed_out:
                raise RuntimeError(f"Stage {index} timed out")
            if not exited_cleanly:
                raise RuntimeError(
                    response.stderr.strip() or f"Stage {index} failed with exit code {response.exit_code}"
                )
            for name in required:
                path = workspace / name
                if path.resolve() != path or not path.is_file() or not path.stat().st_size:
                    raise RuntimeError(f"Stage {index} produced no usable {name}")
            if is_cancelled():
                raise RuntimeError("Protocol cancelled by user.")
            result["ok"] = True
        except Exception as exc:
            result["error"] = sanitize_failure_message(str(exc))[:500] or f"Stage {index} failed"
            raise
        finally:
            receipt["stages"].append({**source, **result})
            emit(AgentEvent(type="execution_completed", metadata=result))
            status = "completed" if result["ok"] else "failed"
            change = {**update, "status": status}
            if not result["ok"]:
                change["error"] = result.get("error", "Stage interrupted")
            emit(AgentEvent(type="todo_write", metadata=change))
        summary = stdout.strip().splitlines()[-1] if stdout.strip() else "Completed"
        summaries.append(f"- **{stage['title_zh']}**: `{summary}`")
    return summaries
