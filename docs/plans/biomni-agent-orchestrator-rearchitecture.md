# Biomni Agent Orchestrator Rearchitecture Plan

## Why this plan exists

The PBMC single-cell RNA-seq smoke prompt exposed a product-level gap: the UI can submit a long biomedical task, but the current A1/go_stream path may leave the user at `正在生成回答…` with no actionable progress. This is not just a frontend issue. It is an orchestration issue: the product shell needs a controller that emits durable progress, executes tools step by step, observes results, recovers from failures, and writes artifacts.

## Current architecture facts

- Fusion API owns sessions, messages, files, artifacts, runs, replay, and SSE in `services/fusion_api/app/main.py`.
- Biomni runtime client consumes the shadow runtime SSE stream in `biomni/agent/runtime_client.py`.
- `BiomniRuntimeAdapter` wraps A1 in `biomni/agent/runtime_adapter.py`, maps legacy `A1.go_stream` / `go_stream_events` outputs to `AgentEvent`, and discovers workspace artifacts.
- A1 currently remains a monolithic biomedical agent loop in `biomni/agent/a1.py`, with `go_stream` emitting graph value updates after nodes complete and optional token deltas through `go_stream_events`.
- Plan/todo UI state is driven by structured events parsed from model/tool output (`todo_write`, `plan_created`, `plan_step_*`) rather than by an independent product controller.
- Executor services already provide the right future boundary for Python/R/Bash execution, but the model-owned execution loop is still too black-box for long multi-step research tasks.

## Problem statement

For课题级 tasks, the system needs more than final-answer streaming. It needs an agent operating loop:

1. Create a plan.
2. Start one step.
3. Decide and call a tool.
4. Stream tool logs.
5. Observe outputs and artifacts.
6. Update state.
7. Retry or degrade on failure.
8. Produce a final report.

The current A1-first path can satisfy short Q&A and some tool calls, but it cannot guarantee progress visibility, cancellability, or deterministic state transitions for long PBMC-like analyses.

## Architectural decision

Preserve Biomni A1, data lake, biomedical prompts, retrieval resources, tools, Python/R/Bash capabilities, and know-how documents. Do not replace them with a generic framework. Instead, introduce a new Fusion Agent Orchestrator as the product-owned controller and progressively move A1 behind domain-service/tool interfaces.

Target role split:

```text
React/Fusion UI
  -> Fusion API: durable run/session/event/replay/artifact surface
  -> Fusion Agent Orchestrator: plan/act/observe/recover/report loop
  -> Biomni domain layer: data lake, tools, retrieval, A1 advisory/writing capability
  -> Executor environments: Python/R/Bash/profiled omics runtimes
```

## Core design principles

1. **No black-box long runs**: every run emits heartbeat/progress events even when the underlying runtime is blocked.
2. **Model decides actions, controller owns state**: the model can choose tools, but the orchestrator owns run/step lifecycle transitions.
3. **Actions produce observations**: every tool call returns structured stdout/stderr/exit/artifact metadata before the next model decision.
4. **Biomni is domain intelligence, not the only harness**: keep A1 useful but stop treating a single `go_stream` generator as the entire product runtime.
5. **Artifacts are first-class**: files are detected, deduplicated, previewed, replayed, and attributed to steps.
6. **Safe degradation**: if public data download or heavy package imports fail, the orchestrator must explain, degrade to built-in/sample/synthetic data, and still finish a minimal reproducible result.

## Target event protocol

Minimum event lifecycle:

- `run_started` or current `trace` phase `runtime_started`
- `run_heartbeat` or current `trace` phase `runtime_heartbeat`
- `plan_created`
- `plan_step_started`
- `tool_call_started`
- `execution_stdout` / `execution_stderr`
- `execution_completed`
- `artifact_created`
- `plan_step_completed` / `plan_step_failed`
- `final_answer`
- `done`
- `error` / `failure_converged` / `run_cancelled`

Compatibility note: until the event schema is widened, use `trace` with `metadata.phase = runtime_heartbeat` for heartbeat events.

## Phased implementation

### Phase 0 — Make long runs observable

Goal: stop the UI from appearing frozen during long runtime waits.

- Add Fusion API heartbeat wrapping around runtime event iteration.
- Persist and stream heartbeat trace events with stable run IDs and ordered sequences.
- Add idle-timeout configuration for future hard failure/cancel behavior.
- UI can continue hiding low-value lifecycle traces by default, but the run must be inspectable in traces/run detail.

Acceptance:

- A runtime that waits before yielding final answer produces heartbeat SSE before final answer.
- Run events remain ordered and replayable.
- No secret leakage in heartbeat/error paths.

### Phase 1 — Minimal Orchestrator scaffold

Goal: introduce controller-owned step execution without replacing A1.

- Add `biomni/agent/orchestrator.py` with a small interface:
  - `stream_task(message, workspace, tools) -> Iterator[AgentEvent]`
  - plan creation
  - step start/complete/fail
  - final answer
- First vertical slice: deterministic synthetic task using executor to write a CSV artifact.
- A1 remains available as `ask_biomni_a1`/domain-advisor tool, not removed.

Acceptance:

- A test task creates plan, runs Python, streams stdout, creates artifact, completes plan, answers.
- Fusion API can route opt-in orchestrator mode without breaking A1 mode.

### Phase 2 — Tool protocol and executor profiles

Goal: let the model choose tools while the controller executes them.

- Define tool schemas for `execute_python`, `execute_r`, `execute_bash`, `retrieve_biomni_tools`, `retrieve_biomni_data`, and `write_report`.
- Add profile metadata: `single_cell`, `bulk_rna`, `spatial`, `proteomics`, `general`.
- Stream stdout/stderr from executor to SSE.

Acceptance:

- Tool call events include input, output summary, exit code, duration, and artifacts.
- Model receives observations between actions.

### Phase 3 — PBMC research-task vertical slice

Goal: complete a small reproducible PBMC-like analysis end-to-end.

- Use public or built-in data if available.
- If download/import fails, degrade to a deterministic synthetic AnnData-like table and state the limitation.
- Generate:
  - `results/qc_summary.csv`
  - `results/cluster_markers.csv`
  - `results/umap_clusters.png`
  - `results/analysis_report.md`

Acceptance:

- Results appear once in the artifact panel.
- CSV preview works.
- PNG preview/download works.
- Final answer cites data source, steps, findings, paths, limitations.

### Phase 4 — Product hardening

- Cancel and retry by run/step.
- Step-level logs and artifact attribution.
- Run timeout policies.
- Environment/package manifests.
- Browser e2e for long-running task progress.
- Documentation for adding new omics executor profiles.

## Open-source design references

- OpenHands-style runtime separation: actions are executed in a sandbox/runtime and returned as observations to the agent controller.
- Codex-style workspace-first execution: agent operations are visible, reversible, and verified in a concrete workspace.
- Avoid direct framework replacement: do not import Dify/Flowise/OpenHands as the new product; borrow the controller/runtime/action-observation pattern.

## Immediate next vertical slice

Implement Phase 0 first because it is prerequisite observability for all later phases:

1. Add a failing Fusion API test proving a slow runtime emits heartbeat before final answer.
2. Add heartbeat wrapper around runtime event iteration.
3. Persist heartbeat events in run event store.
4. Run focused tests, full regression, frontend build, Docker/browser smoke.
5. Commit with Lore protocol.
