from pathlib import Path

ROOT = Path("services/fusion_web/src")


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def read_store_sources() -> str:
    store_dir = ROOT / "store"
    files = [
        store_dir / "storeHelpers.ts",
        store_dir / "useOmicsStore.ts",
        *sorted((store_dir / "slices").glob("*.ts")),
    ]
    return "\n".join(p.read_text(encoding="utf-8") for p in files)


def test_fusion_web_declares_canonical_agent_event_domain_contracts():
    source = read("domain/agentEvents.ts")

    assert "export type TaskStatus = 'pending' | 'in_progress' | 'completed' | 'failed'" in source
    assert "export type TodoWritePayload" in source
    assert "export type PlanApprovalState" in source
    assert "export interface TraceRecord" in source
    assert "export interface ArtifactRecord" in source
    assert "normalizeTaskStatus" in source
    assert "running" in source and "in_progress" in source
    assert "error" in source and "failed" in source
    assert "normalizeAgentEvent" in source


def test_plan_reducer_handles_todo_write_and_enforces_single_in_progress():
    source = read("store/reducers/planReducer.ts")

    assert "handleTodoWrite" in source
    assert "handlePlanStepEvent" in source
    assert "ensureSingleInProgress" in source
    assert "step.status === 'in_progress'" in source
    assert "status: 'pending'" in source
    assert "plan_step_started" in source
    assert "plan_step_completed" in source
    assert "plan_step_failed" in source


def test_trace_and_artifact_reducers_are_store_backed():
    trace_reducer = read("store/reducers/traceReducer.ts")
    artifact_reducer = read("store/reducers/artifactReducer.ts")
    plan_reducer = read("store/reducers/planReducer.ts")
    store = read_store_sources()

    assert "appendTraceFromEvent" in trace_reducer
    assert "handleTraceUpdate" in trace_reducer
    assert "handleArtifactCreated" in artifact_reducer
    assert "normalizeAgentEvent" in trace_reducer
    assert "handleTodoWrite" in plan_reducer
    assert "handlePlanStepEvent" in store
    assert "appendTraceFromEvent" in store
    assert "handleArtifactCreated" in store
    assert "planApproval" in store


def test_artifact_projection_deduplicates_live_and_reloaded_results_by_path():
    artifact_reducer = read("store/reducers/artifactReducer.ts")
    store = read_store_sources()

    assert "dedupeArtifactsByPath" in artifact_reducer
    assert "artifact.path === path" in artifact_reducer
    assert "dedupeArtifactsByPath(artifacts.map(mapFileToArtifact))" in store
    assert "handleArtifactCreated(state.artifacts, agentEvent)" in store


def test_react_stream_preserves_live_orchestrator_plan_and_artifacts_when_projection_lags():
    store = read_store_sources()
    submit_body = store.split("submitMessage: async (", 1)[1].split("stopStreaming:", 1)[0]
    reconcile_body = store.split("async function reconcileRunState(", 1)[1].split(
        "export async function attachToActiveRun(", 1
    )[0]

    assert "reconcileRunState(" in submit_body
    assert "const livePlanSteps = get().planSteps" in reconcile_body
    assert "const liveArtifacts = get().artifacts" in reconcile_body
    assert "const projectedArtifacts = dedupeArtifactsByPath(artifacts.map(mapFileToArtifact))" in reconcile_body
    assert "artifacts: projectedArtifacts.length > 0 ? projectedArtifacts : liveArtifacts" in reconcile_body
    assert "planSteps: planSteps.length > 0 ? planSteps.map(mapPlanStep) : livePlanSteps" in reconcile_body


def test_plan_reducer_completes_lingering_in_progress_steps_on_successful_done():
    reducer = read("store/reducers/planReducer.ts")
    router = read("services/agentEventRouter.ts")

    assert "completeInProgressSteps" in reducer
    assert "event.type === 'done'" in reducer
    assert "metadata.ok === true" in reducer
    assert "status: 'completed'" in reducer
    assert "case 'done':" in router
    assert "actions.onPlanEvent(event)" in router
