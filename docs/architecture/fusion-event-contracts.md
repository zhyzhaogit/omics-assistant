# Fusion Event Contracts

This document defines the canonical event/state contract for the Fusion Web and Fusion API control plane. It is the compatibility layer between Biomni A1 legacy events and the productized state-driven UI.

## Task status contract

Frontend domain code uses the canonical union:

```ts
type TaskStatus = 'pending' | 'in_progress' | 'completed' | 'failed';
```

Compatibility mapping from existing wire/storage values:

- running -> in_progress
- error -> failed
- failed -> failed
- completed -> completed
- pending -> pending
- unknown -> pending plus a trace warning

Invariant: only one plan step may be `in_progress` at a time. When one step becomes `in_progress`, other non-terminal `in_progress` steps must fall back to `pending`.

## TodoWritePayload

```ts
type TodoWritePayload =
  | {
      mode: 'create';
      steps: Array<{ title: string; description?: string; status?: TaskStatus }>;
    }
  | {
      mode: 'update_step';
      step_num: number;
      status: TaskStatus;
      description?: string;
      error?: string;
    };
```

`todo_write` is the preferred future event. Current compatibility events remain supported:

- `plan_created`
- `plan_step_started`
- `plan_step_completed`
- `plan_step_failed`

## EnterPlanMode / ExitPlanMode

`EnterPlanMode` maps to an `enter_plan_mode` event. `ExitPlanMode` maps to an `exit_plan_mode` event.

Plan approval state:

- `idle`
- `pending`
- `approved`
- `rejected`
- `expired`
- `cancelled`

Required approval fields:

- `approval_id`
- `run_id`
- `session_id`
- `summary`
- `steps`
- `created_at`
- optional `expires_at`

Phase 4A supports persisted approval state and UI gating only. A1 pause/resume is not claimed until a checkpoint/resume control channel is tested. If resume is unavailable, approval must start a clearly labeled follow-up run.

## Main LLM events

- `assistant_delta`
- `tool_call_started`
- `tool_call_completed`
- `tool_result`
- `final_answer`
- `done`
- `error`
- `failure_converged`

## Platform bypass events

These events may occur while the LLM is blocked on tool execution:

- `tool_call_log`
- `tool_call_delta`
- `execution_started`
- `execution_stdout`
- `execution_stderr`
- `execution_completed`
- `artifact_created`

Executor streaming must use a single ordered event sequencer. Independent stdout/stderr pumps may produce internal records, but Fusion API assigns the persisted sequence centrally. `execution_completed` must be emitted after stdout/stderr records are drained, and a final `tool_result` remains available for A1 observation compatibility.

## Artifact watchdog

The artifact watchdog discovers files written under the allowed workspace root when explicit `artifact_created` events are missing or incomplete. It must:

- reject unsafe paths and path traversal;
- ignore data-lake writes because the data lake is read-only;
- dedupe by normalized relative path plus stable metadata such as size/mtime or content hash;
- preserve existing explicit `artifact_created` events;
- never delete workspace physical files during metadata/session cleanup.

## Unknown event policy

Unknown events are persisted as trace-compatible records and surfaced as non-fatal trace warnings. They must not crash the React UI or interrupt SSE parsing unless the stream itself fails.

## Background Run Lifecycle, Disconnect vs Cancel, and Resumable SSE

Run execution is decoupled from HTTP SSE connection lifetime:

- `POST /api/v1/sessions/{session_id}/messages` starts run execution in a detached background task managed by the Fusion API process and subscribes the HTTP response to that run's ordered persisted event log.
- **Per-session serialization & cross-session concurrency**: At most one active (`running`) run is permitted per session (concurrent submissions to the same session fail with `409 Conflict`). Runs in different sessions may execute concurrently in the background, subject to existing downstream executor limits.
- **Disconnect (`disconnect`)**: Closing or aborting an SSE HTTP connection (`POST .../messages` or `GET .../runs/{run_id}/stream`, e.g., browser reload, network drop, or switching sessions) **only unsubscribes that HTTP reader**. It MUST NOT cancel the run, kill the executor process, or reset executor namespace state. The background run continues to completion and persists all events, messages, artifacts, and governance snapshots.
- **Cancel (`cancel`)**: Only an explicit `POST /api/v1/sessions/{session_id}/runs/{run_id}/cancel` (or unrecoverable runtime/executor failure/timeout or API restart reconciliation) initiates run cancellation, process-group termination in the executor, and Durable Stop Proof recording (`run_cancelled` event with `accepted`/`terminated`/`namespace_reset` receipt).

### SSE Frame Format & Resumable Run Stream

Both `POST /api/v1/sessions/{session_id}/messages` and `GET /api/v1/sessions/{session_id}/runs/{run_id}/stream` emit identical SSE frames from the persisted per-run ordered event log:

```text
id: <sequence>
event: <event.type>
data: <AgentEvent JSON>

```

`GET /api/v1/sessions/{session_id}/runs/{run_id}/stream` supports resuming a run stream without duplicates or missed events:

- **Cursor parameters**: accepts optional query parameter `after_sequence` (non-negative integer, default `0`) and/or standard HTTP header `Last-Event-ID` (non-negative integer). When both are supplied, the effective cursor is `max(after_sequence, Last-Event-ID)`. Invalid values return `400 Bad Request`.
- **Replay + live tail**: emits every persisted event for `run_id` with `sequence > cursor` in strictly increasing sequence order, then seamlessly tails live events as they are persisted until the run finishes (`completed`, `failed`, or `cancelled`, or worker exit on pending unconfirmed cancellation). If the run is already finished when the client connects, all remaining events with `sequence > cursor` are replayed and the stream closes cleanly.

## REST / SSE API v1 Namespace & Unified Error Envelope

All control-plane API endpoints are served under `/api/v1/`:

- Auth: `/api/v1/auth/{config,me,session,csrf,login,register,logout,logout-all}`
- Capabilities: `/api/v1/capabilities`
- Projects & Templates: `/api/v1/projects`, `/api/v1/projects/{project_id}`, `/api/v1/projects/{project_id}/tasks`, `/api/v1/projects/{project_id}/memories`, `/api/v1/templates`, `/api/v1/templates/{template_id}`
- Sessions & Streaming: `/api/v1/sessions`, `/api/v1/sessions/{session_id}`, `/projection`, `/events`, `/traces`, `/files`, `/files/upload`, `/files/{file_id}/{preview,content}`, `/artifacts`, `/artifacts/tree`, `/artifacts/{artifact_id}/{preview,content}`, `/plan`, `/tasks`, `/tasks/{task_id}`, `/runs`, `/runs/{run_id}`, `/runs/{run_id}/stream` (SSE), `/runs/{run_id}/cancel`, `/plan-approval`, `/runs/{run_id}/plan-approval`, `/messages` (SSE)
- Governance & Replay: `/api/v1/sessions/{session_id}/{contract,governance/finalize,bio/validation-primers,scientific-report,export-dossier,signoff,memories,replay}` (`POST .../replay` returns authoritative `view_url: "/replay/{share_id}/view"`), `/api/v1/memories/{memory_id}/approve`, `/api/v1/replays/{share_id}`
- Health & SPA Shell (unversioned): `/health`, `/`, `/app`, `/app/{path:path}`, `/login`, `/login/{path:path}`, `/replay/{share_id}/view`, `/favicon.ico`

Every 4xx/5xx API error response returns a structured JSON envelope:

```json
{
  "error": {
    "code": "validation_error",
    "message": "Human-readable error summary",
    "details": []
  },
  "detail": "Human-readable error summary"
}
```
