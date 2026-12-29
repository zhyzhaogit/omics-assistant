# Fusion Event Contracts

This document defines the Omics Assistant event and state contract. The [native agent](../../services/agent_runtime/app/native_agent/) emits [runtime events](../../omics_assistant/agent/events.py). [Fusion API](../../services/fusion_api/app/routers/runs.py) persists them by session and run, then streams them to [Fusion Web](../../services/fusion_web/src/domain/agentEvents.ts).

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
      steps: Array<{ title: string; description?: string; status?: TaskStatus | string }>;
    }
  | {
      mode: 'update_step';
      step_num: number;
      status: TaskStatus | string;
      description?: string;
      error?: string;
    };
```

The native agent emits `todo_write`. The [plan reducer](../../services/fusion_web/src/store/reducers/planReducer.ts) also handles these events in stored histories:

- `plan_created`
- `plan_step_started`
- `plan_step_completed`
- `plan_step_failed`

## Message ownership, review and retry

- Each newly persisted user or assistant message carries its own `run_id`. Projection messages expose `has_report: true` on assistant turns with a completed, session-bound frozen report, and `can_retry: true` on terminal chat requests with a recorded input snapshot and matching conversation prefix. Summaries, cloned turns and unbound legacy messages have no implied run. A review must always request the indicated run.
- Queued, running and approval-pending runs reserve their session against deletion, concurrent admission and compaction. Compaction checks the exact source messages in the write transaction. A changed history returns `409` so a concurrent turn survives.
- A retry posts the original `message`, an empty `files` array and `retry_run_id` to the session's messages endpoint. The server checks session ownership, restores the source request settings, effective inputs and study design, verifies the file identities and SHA-256 digests, and starts a new run. Missing, changed or unverifiable inputs require a new request. The current composer draft and files are independent of a retry.
- Fusion copies verified inputs to a fresh working directory scoped to the new run. The runtime uses that directory for execution and artifact discovery, including after approval recovery. Fusion publishes the results under the new run's archive and includes the original input set in the dossier.
- Before cleaning a retry directory, Fusion archives partial results even when the user rejects an approval after a restart. A failed archive leaves the working files in place and emits a `finalization_failed` error. The cancellation receipt still records termination.
- Uploading a duplicate name returns 409 unless the caller explicitly requests replacement. Home-page uploads and the subsequent message share a newly allocated session.
- A running or suspended analysis keeps its selected inputs. Replacing, re-registering or deleting an input in use returns `409`. Unrelated new uploads remain available for later requests. Removal of a registered file requires successful removal from the workspace or confirmation that the file is already absent.
- Before ordinary execution Fusion keeps a private recovery copy of each available registered input and any bound archive. Unchanged files reuse their copy. If execution changes or removes a protected input, Fusion restores the original after execution stops, records a finalization failure and withholds the answer and scientific report. Cancellation still requires stop confirmation. A user edit or deletion through the file API supersedes the previous registration. Recovery copies live beside the SQLite database in its `.inputs` directory, outside the executor mount.
- Admission reserves the effective input paths, including an empty selection, before hashing. An ordinary turn shares its session workspace and may see other files there. Its manifest fingerprints the bound inputs and the outputs of that run. An archived input retains its full snapshot path so a later output of the same name has a separate fingerprint. The preview links for outputs resolve against the report's own run and digest.
- A file reference selected in the composer is also an explicit entry in `files`. For an archived output, the path is `.artifacts/<run_id>/<sha256>/<relative_path>`. Fusion accepts only a registered snapshot from this session and verifies its content. A later retry copies exactly the selected version. A textual task reference stays in the message.

## EnterPlanMode / ExitPlanMode & Real HITL Interrupt / Edit-and-Resume

`POST /api/v1/sessions/{session_id}/messages` accepts an optional `execution_mode`:

```ts
type ExecutionMode = 'run' | 'plan'; // default: 'run'
```

- In `run` mode, the agent can call `enter_plan_mode` to resolve statistical or experimental-design ambiguity.
- In `plan` mode, lightweight read-only inspection can run automatically. Before modeling, plotting or writing deliverables, the agent calls `enter_plan_mode` and waits for a decision on that run.

### Plan Approval State & Run Status Transitions

Plan approval state:

- `idle`
- `pending`
- `approved` (covers both `approve` and `edit_and_resume`)
- `rejected`
- `expired`
- `cancelled`

Run status lifecycle across HITL suspension:

`running` -> `awaiting_approval` (on `enter_plan_mode`) -> `running` (on `approve` or `edit_and_resume`) -> `completed` | `failed` | `cancelled` (on `reject` or explicit cancel).

`awaiting_approval` is an active run status:
- `GET /api/v1/sessions` and project task listings report `latest_run_status: "awaiting_approval"`.
- `GET /api/v1/sessions/{session_id}/projection` returns the suspended run as `active_run`.
- Concurrent message submission to the same session fails with `409 Conflict`.
- Once the runtime confirms termination, Fusion API marks the run and its pending approval as `cancelled`.

### Plan Approval Events

- **`enter_plan_mode`** (approval requested):
  - `content`: human-readable summary of the proposed plan or package installation request
  - `metadata`:
    - `approval_id`: required string
    - `approval_kind`: `'plan' | 'package_install'` (default `'plan'`, always included)
    - `package_request`: optional object (included when `approval_kind === 'package_install'`):
      - `ecosystem`: `'python' | 'r'`
      - `packages`: array of 1–20 validated package specs (PEP 508 for Python; CRAN/Bioconductor name for R)
      - `source`: optional `'pypi' | 'cran' | 'bioconductor' | null`
      - `reason`: optional string
      - `env_id`: optional string (project environment identifier, 1:1 with `project_id`)
    - `plan_id`: optional string
    - `steps`: array of `{ id?, title, status?, description? }`
    - `inspected_context`: optional object summarizing automated read-only inspection findings
    - `execution_mode`: `'run' | 'plan'`
    - `phase`: `'plan_approval_requested'`
- **`plan_approved`** (approval resolved & resumed in-place):
  - `metadata`:
    - `approval_id`: string
    - `action`: `'approve' | 'edit_and_resume'`
    - `decision`: `'approved'`
    - `feedback`: optional string (required when `action === 'edit_and_resume'`)
    - `resumed`: boolean (`true` when the runtime reports a live resume or Fusion API selects a saved checkpoint for recovery)
    - `phase`: `'plan_resumed'`
- **`plan_rejected`** (approval rejected):
  - `metadata`:
    - `approval_id`: string
    - `action`: `'reject'`
    - `decision`: `'rejected'`
    - `feedback`: optional string
    - `reason`: optional string (mirrors `feedback`)
- **`exit_plan_mode`**: emitted only when explicitly requested by model plan-tool output.

### Plan Approval Resolution API

`POST /api/v1/sessions/{session_id}/runs/{run_id}/plan-approval`

Use the `session_id`, `run_id` and `approval_id` from the same pending approval. After a reload, retrieve the pending record from `GET /api/v1/sessions/{session_id}/plan-approval` before submitting a decision.

Request JSON:
```json
{
  "approval_id": "approval-...",
  "action": "approve",
  "feedback": "Optional user modification instructions or rejection reason"
}
```

- `action`: `'approve' | 'edit_and_resume' | 'reject'`
- `feedback`: optional string; MUST be non-empty when `action === 'edit_and_resume'` (422 otherwise).

Response JSON (`200 OK`):
```json
{
  "approval": {
    "approval_id": "approval-...",
    "session_id": "sess-1",
    "run_id": "run-1",
    "plan_id": "plan-1",
    "status": "approved",
    "summary": "...",
    "steps": [],
    "feedback": null,
    "reason": null,
    "created_at": "...",
    "updated_at": "...",
    "decided_at": "..."
  },
  "event": { "...": "persisted EventRecord (plan_approved | plan_rejected)" },
  "run": { "...": "updated RunRecord" },
  "action": "approve",
  "resumed": true
}
```

- On `approve` or `edit_and_resume`, Fusion API returns the run to `running` under the same `run_id`. The latter action passes the user's `feedback` to the agent.
- Before either approval action, Fusion checks the saved input references against the run and the bytes in the execution workspace, including the isolated retry directory. Changed inputs return `409` while the decision is still pending. Rejection remains available. A user edit invalidates the remaining calls proposed alongside the old plan.
- After a restart, Fusion API can resume a saved checkpoint when the live gate is unavailable and the run has no active worker. A pending cancellation takes precedence and makes the decision return `409`. The recovery worker must start before the API consumes the checkpoint. A startup failure returns `503` and leaves the pending approval available for retry. Reconnect to the same run's stream to follow recovery.
- After an API-only restart the previous runtime socket has no consumer. Before approving a saved checkpoint, the API sends the internal runtime action `release` for the exact pending approval. This retires the abandoned wait without authorizing work. Recovery uses a new stream on the same run ID. If release cannot be confirmed, the API returns `503` and keeps the checkpoint pending. The public approval endpoint accepts only `approve`, `edit_and_resume` and `reject`.
- Each invocation gets its own internal graph thread. On recovery the saved API checkpoint supplies the conversation and the approved plan. Releasing an abandoned stream records no user decision. Only `approve` and `edit_and_resume` can open a recovery stream.
- On a later approval in the same run, recovery also supplies the preceding decisions from the control plane in order. User edits take precedence over the proposals they changed. Earlier installation requests are historical context only. A package decision in plan mode still requires plan approval before analysis unless this run already received it.
- An execution failure invalidates the remaining precomputed actions in that model response. The agent sees the failed and skipped tool results before deciding on a corrective action. Read-only skill lookup can continue.
- The runtime reconstructs the plan tool call and the confirmed result in model history, including any edits. This pair exists only in the model input. It produces no second approval event. Package installations still require their own decision.
- On `reject`: wakes the suspended checkpoint cleanly, marks the approval `rejected`, transitions the suspended run to `cancelled`, and emits terminal `done` (`ok: false, rejected: true`) without raising a runtime error.
- On checkpoint timeout (`BIOMNI_PLAN_APPROVAL_TIMEOUT_SECONDS`): marks the approval `expired`, emits `error` (`error_code: "plan_approval_timeout"`), and fails the run cleanly without leaking threads/tasks.

### Package Install Approval (`request_package_install`)

The agent must request approval through the [`request_package_install` tool](../../services/agent_runtime/app/native_agent/tools.py) for missing packages in the project's isolated environment. Direct package installation inside `execute_code` is prohibited. The tool accepts these arguments:

- `ecosystem`: `'python' | 'r'`
- `packages`: non-empty list of at most 20 specs matching strict PEP 508 (Python) or CRAN/Bioconductor (R) regexes (no leading `-`, URLs, paths, whitespace, or shell metacharacters).
- `source`: optional `'pypi'` (Python) or `'cran' | 'bioconductor'` (R).
- `reason`: optional rationale string.

The runtime reuses the existing `enter_plan_mode` event (with `approval_kind: 'package_install'` and `package_request`) and `PlanApprovalGate` / `POST /api/v1/sessions/{session_id}/runs/{run_id}/plan-approval`:

- **`approve`** lets the runtime install the requested packages on the same run.
  1. Emits `trace` (`metadata.phase = 'package_install_started'`, `approval_id`, `ecosystem`, `packages`, `env_id`) **before** the blocking install call starts.
  2. Calls executor `POST /envs/{env_id}/packages` and refreshes project environment provenance on success.
  3. Emits `trace` (`metadata.phase = 'package_install_completed'`, `approval_id`, `ecosystem`, `packages`, `env_id`, `ok`, `installed`, `duration_seconds`, `error`) once finished.
  4. Returns the installation result or failure details to the agent.
- **`edit_and_resume`** passes the user's instructions to the agent and skips installation.
- **`reject`**: terminates cleanly without calling `install_project_packages`, emitting `plan_rejected_terminated` trace with `feedback || 'Package installation rejected by user.'`.

### Runtime Provenance `project_env` Snapshot

The `trace` event with `metadata.phase = 'runtime_provenance'` includes an optional `metadata.provenance.project_env` object (from executor `GET /envs/{env_id}/packages`) capturing the project's Python and R overlay packages, requested specs, generations, and disk usage. It is fetched at run start, refreshed after mid-run HITL package installs, and refreshed again immediately before emitting `runtime_provenance`.

### Streaming Project Package Install SSE (`POST /api/v1/projects/{project_id}/packages/stream`)

For manual package installation in the Project Dependencies modal, `POST /api/v1/projects/{project_id}/packages/stream` streams real-time installation progress over SSE (owner-scoped, CSRF required; preflight validation, lock contention, quota exhaustion, and upstream unavailability return normal HTTP `422` / `409` / `507` / `503` errors before the stream opens):

- `install_started`: `{"type": "install_started", "metadata": {"env_id", "ecosystem", "packages", "source"}}`
- `install_stdout`: `{"type": "install_stdout", "content": "..."}`
- `install_stderr`: `{"type": "install_stderr", "content": "..."}`
- `install_completed`: `{"type": "install_completed", "metadata": <InstallPackagesResponse>}`
- `error`: `{"type": "error", "content": "...", "metadata": {"error_code", "http_status"?}}`

Internal R package listing markers (`__BIOMNI_PKG__\t...`) are stripped before forwarding `install_stdout`.

### Runtime SSE Keepalive Heartbeats

During long approval waits or model calls, the [runtime service](../../services/agent_runtime/app/main.py) emits SSE comment heartbeats (`: keepalive\n\n`, default every 25s via `BIOMNI_RUNTIME_SSE_KEEPALIVE_SECONDS`). Clients ignore these comment lines.

## Artifact & File Preview Contract

`GET /api/v1/sessions/{session_id}/artifacts/{artifact_id}/preview` and `GET /api/v1/sessions/{session_id}/files/{file_id}/preview` return discriminated preview payloads by `kind`:

- `image`: `{ "kind": "image", "name": "...", "content_url": "/api/v1/sessions/.../content" }`
- `table` (`.csv`, `.tsv`): `{ "kind": "table", "name": "...", "columns": [...], "rows": [...], "truncated": bool }`
- `markdown` (`.md`, `.markdown`): `{ "kind": "markdown", "name": "...", "content": "...", "truncated": bool }`
- `html` (`.html`, `.htm`, intercepted before plain text):
  ```json
  {
    "kind": "html",
    "name": "report.html",
    "content_url": "/api/v1/sessions/.../content",
    "html_content": "<!doctype html>...",
    "content": "<!doctype html>...",
    "truncated": false
  }
  ```
  Frontend MUST render `html_content` inside `<iframe sandbox="allow-scripts" srcDoc={...}>` (NEVER `allow-same-origin`).
- `pdf` (`.pdf`):
  ```json
  {
    "kind": "pdf",
    "name": "figure.pdf",
    "content_url": "/api/v1/sessions/.../content?inline=1",
    "download_url": "/api/v1/sessions/.../content"
  }
  ```
  `/content?inline=1` serves `Content-Disposition: inline` for safe embeddable media types (such as `application/pdf`, `image/*`, `text/plain`), while keeping `Content-Disposition: attachment` for downloads and always forcing `attachment` for `text/html`.
- `notebook` (`.ipynb`):
  ```json
  {
    "kind": "notebook",
    "name": "analysis.ipynb",
    "content_url": "/api/v1/sessions/.../content",
    "language": "python",
    "nbformat": 4,
    "cell_count": 2,
    "cells": [
      {
        "index": 0,
        "cell_type": "markdown",
        "source": "# Report",
        "execution_count": null,
        "outputs": []
      },
      {
        "index": 1,
        "cell_type": "code",
        "source": "print(1)",
        "execution_count": 1,
        "outputs": [{ "output_type": "stream", "name": "stdout", "text": "1\n" }]
      }
    ],
    "truncated": false
  }
  ```
  If a `.ipynb` cannot be parsed or exceeds preview byte limits, `cells` is `[]`, `truncated` is `true`, and `parse_error` + bounded `content` are included.
- `code` (`.py`, `.r`, `.R`, `.sh`, `.bash`, `.json`, `.yaml`, `.yml`, `.toml`, `.sql`, `.js`, `.ts`, `.css`, `.xml`):
  ```json
  {
    "kind": "code",
    "name": "deseq2.R",
    "language": "r",
    "extension": ".r",
    "content": "...",
    "truncated": false
  }
  ```
- `text` (`.txt`, `.log`, other `text/*`): `{ "kind": "text", "name": "...", "content": "...", "truncated": bool }`
- `file` (fallback binary): `{ "kind": "file", "name": "...", "content_url": "/api/v1/sessions/.../content" }`

## Main LLM events

- `assistant_delta`
- `tool_call_started`
- `tool_call_completed`
- `tool_result`
- `final_answer`
- `done`
- `error`
- `failure_converged`

The executor marks admission rejection before a lease is granted with `X-Executor-Admission: busy` or `disk` on HTTP 503. Only a direct rejection before the first stream event produces `executor_execution_rejected`. Unmarked 503 responses and interrupted streams still require stop reconciliation.

Fusion streams draft `assistant_delta` events as they arrive. Tool dispatch, subsequent execution or an error invalidates any earlier draft and candidate answer. Once input integrity and output archival have been checked, Fusion commits the accepted `final_answer`, the assistant message and the terminal run state together. An explicit explanation after a failed execution can be retained with `done.ok=false`. A rejected success claim cannot become a report.

## Platform bypass events

These events may occur while the LLM is blocked on tool execution:

- `tool_call_log`
- `tool_call_delta`
- `execution_started`
- `execution_stdout`
- `execution_stderr`
- `execution_completed`
- `artifact_created`

Executor streaming must use a single ordered event sequencer. Fusion API assigns the persisted sequence centrally. The runtime drains stdout and stderr before `execution_completed` and reports the tool outcome in `tool_result`. An execution can succeed only with an integer zero exit code and no failure, timeout or cancellation. Explicit session and run IDs on an executor response must match the request, including on streamed output. An execution receipt ends its action. Duplicate completions and output following a terminal receipt invalidate success.

The runtime and Fusion independently account for each `action_id`. A completed execution carries the original `run_id`, a boolean `ok`, integer `exit_code` and boolean `cancelled` and `timed_out`. Recovery requires an independent successful action started after the confirmed failure or rejection. A completion that refers to a different action leaves the first action open. A new dispatch invalidates an earlier stop receipt. An explicit uncertainty signal or an open action at the end of a stream requires a termination request and keeps the workspace reserved until confirmation. A tool argument stream cut short before the provider finishes must stop before dispatch.

## Artifact watchdog

The [artifact watchdog](../../services/fusion_api/app/artifact_helpers.py) compares workspace snapshots by relative path, size and modification time. It skips registered inputs and artifacts, excludes paths outside the workspace and preserves source files during reconciliation. External data mounts remain read-only.

For each newly discovered run output, Fusion API archives a snapshot and records `artifact_created` with the owning `run_id` and original `source_path`. Use the archived artifact ID and SHA-256 to verify a download when later runs reuse a filename.

## Unknown event policy

Unknown events are persisted as trace-compatible records and surfaced as non-fatal trace warnings. They must not crash the React UI or interrupt SSE parsing unless the stream itself fails.

## Background Run Lifecycle, Disconnect vs Cancel, and Resumable SSE

Run execution is decoupled from HTTP SSE connection lifetime:

- `POST /api/v1/sessions/{session_id}/messages` starts run execution in a detached background task managed by the Fusion API process and subscribes the HTTP response to that run's ordered persisted event log.
- **Concurrency**. A session permits one active run, including `awaiting_approval`. Concurrent submissions to that session return `409 Conflict`. Other sessions can run concurrently within executor limits.
- **Disconnect (`disconnect`)**: Closing or aborting an SSE HTTP connection (`POST .../messages` or `GET .../runs/{run_id}/stream`, e.g., browser reload, network drop, or switching sessions) **only unsubscribes that HTTP reader**. It MUST NOT cancel the run, kill the executor process, or reset executor namespace state. The background run continues to completion and persists all events, messages, artifacts, and governance snapshots.
- **Cancel (`cancel`)**. `POST /api/v1/sessions/{session_id}/runs/{run_id}/cancel` records a cancellation request. A `202` response with `accepted: true` and `terminated: false` leaves the run active pending confirmation. The API returns `503` on rejection or a communication failure. Only an explicit rejection of the initial request withdraws it. A later communication failure or registry miss preserves a pending cancellation. Confirmation commits the cancelled status and its `run_cancelled` receipt together, including the original `cancelled_by`, `terminated` and `namespace_reset`. Partial artifact reconciliation errors are recorded alongside the receipt.
- The UI presents a stop receipt only for a matching session and run with explicit acceptance and termination. A cancelled run status can still be shown when its receipt is unavailable. Intermediate cancellation and executor rejection events stay in the trace. The terminal failure summary and any partial archive failure remain visible.
- **Worker startup and completion**. A failed chat dispatch records `error` with `worker_start_failed` and a failed `done`. A successful chat requires a single terminal runtime `done` with `ok: true` and no conflicting failure signals. A truncated stream leaves partial text in the event history and enters interruption handling. The API checks explicit session and run identities before normalizing any runtime event, including text deltas, final answers and completion. Conflicting identities, duplicate completion or substantive events after completion invalidate the answer. A successful recovery from an executor rejection requires a distinct action with a verified run ID, an explicit boolean success, integer zero exit code and explicit false timeout and cancellation flags.
- **Token accounting**. Native `done.metadata.usage` includes `generate_calls`, `input_tokens`, `output_tokens`, `total_tokens`, `last_input_tokens` and `token_usage_complete`. The flag requires a model call and valid nonnegative integer counts for both sides of every call. If the provider omits the total, the runtime sums the two sides. Inconsistent totals, interrupted calls, missing counts and checkpoint recovery with earlier unaccounted calls make the flag false. A partial receipt still carries known counts. A cost comparison requires explicit completeness on every attempt, including failed attempts.
- **Native cancellation**. The runtime requests an executor fence for the exact run ID. If the first action never gained admission, the fence prevents late dispatch. A transport error alone never proves termination.
- **Fixed protocols**. The API accepts cancellation by recording the request on the parent run. The executor fences each stage ID, including stages awaiting dispatch. The parent stays active until every stage confirms termination and the active worker has recorded its partial execution receipt. On confirmation the parent commits `run_cancelled`, `done` with `ok=false`, and its cancelled status together. A later read or restart can retry pending confirmations.

### Event history and run identity

The message and run streams return `X-Run-Id`. Bind the submitted run when its response headers arrive, before reading its body. Store the last processed sequence with its `session_id` and `run_id`. Sequences can repeat across runs. Reconnect using the original pair and cursor. If the body ends before the first event, resume with `after_sequence=0`.

Only advance the reconnect cursor when the client has consumed the corresponding events. The projection's `latest_sequence_by_run` reports how far the server has persisted events. A higher server value signals a gap to replay, including any assistant text written during the disconnect.

If a message or replay stream ends while the same run is still running, resubscribe with the existing retry budget even when the two sequences match. Use the run's GET stream for recovery. A deliberate disconnect, a session change, or an authorization failure ends automatic reconnection.

[`GET /api/v1/sessions/{session_id}/events`](../../services/fusion_api/app/routers/sessions.py) accepts `limit` (1–1000, default 200), `exclude_deltas` and `after_sequence` (default 0). Keep the filters fixed and pass `pagination.next_after_sequence` to the next page while `pagination.has_more` is true.

| Scope | Meaning of `after_sequence` |
| --- | --- |
| With `run_id` | Exclusive event sequence within that run. A run outside the user's session returns `404`. |
| Without `run_id` | Number of matching events already read across the session. Use this offset only for session history. |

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

## Example Dataset Loader & Session Context Compaction

### One-Click Example Dataset Loader

`POST /api/v1/sessions/{session_id}/load-example`

Request JSON (body optional):
```json
{
  "example_id": "rna_seq_mini"
}
```

- `example_id`: defaults to `"rna_seq_mini"`; unknown identifiers return `404 Not Found`.
- Copies the bundled dataset files safely into `uploads/<filename>` inside the owner's session workspace (atomic overwrite-safe when invoked repeatedly) and registers each file via session file storage.
- Response JSON (`200 OK`):
```json
{
  "example_id": "rna_seq_mini",
  "files": [
    {
      "id": "file-...",
      "name": "counts.csv",
      "path": "uploads/counts.csv",
      "mime_type": "text/csv",
      "size_bytes": 664,
      "sha256": "<sha256>",
      "created_at": "..."
    }
  ],
  "suggested_prompt": "..."
}
```

### Session Context Compaction

`POST /api/v1/sessions/{session_id}/compact`

Request JSON (body optional):
```json
{
  "keep_recent_messages": 4
}
```

- `keep_recent_messages`: integer in `[0, 50]` (default `4`).
- Rejects with `409 Conflict` if the session currently has an active run (`queued`, `running`, or `awaiting_approval`).
- Deterministically summarizes older conversation turns offline into a single structured `role: "assistant"` Research Memo message (preserving research goals, datasets/filenames, statistical methods/findings, and active artifact paths) while keeping the most recent `keep_recent_messages` turns intact.
- Records a `context_compacted` session trace entry and MUST NOT modify or delete workspace files, uploaded inputs (`files`), run records (`runs`), persisted events (`events`), or the SHA-256 artifact ledger (`artifacts`).
- Response JSON (`200 OK`):
```json
{
  "compacted": true,
  "summary": "## 研究上下文备忘（早期对话已压缩）\n...",
  "compacted_message_count": 6,
  "remaining_message_count": 5,
  "estimated_tokens_before": 3200,
  "estimated_tokens_after": 780
}
```
When the session has no eligible older turns to compact, returns `compacted: false`, `summary: ""`, `compacted_message_count: 0`, and unchanged token counts.

## Step 2 Workbench Extensions (Schema v5)

- **Session lineage**: `session` objects returned by `/api/v1/sessions*` and `/projection` include nullable `parent_session_id` and `forked_from_message_index` for forked/duplicated tasks.
- **Session projection additions**: `GET /api/v1/sessions/{session_id}/projection` additionally returns:
  - `notes`: `{ "session_id": "...", "content": "...", "updated_at": "..." | null }`
  - `feedback`: map of stringified 0-based `message_index` to `{ "id", "session_id", "message_index", "rating": "up"|"down", "comment", "created_at", "updated_at" }` (cleared when `POST .../compact` replaces message indices)
  - `follow_ups`: array of deterministic, session-grounded `{ "id", "kind", "label", "prompt" }` suggestions (empty when no assistant turn exists or a run is active)
- **Chat message request & `task_context` additions**:
  - `ChatMessageRequest` accepts optional `selected_skills: string[]` (up to 20 skill IDs; custom skills use `"custom:<slug>"`).
  - The composer binds each selected custom slug to its owner-scoped record ID in `selected_custom_skill_ids`. The API compares this map to the same snapshot it uses to select content. If another record has taken the slug, the run reports the selection as unavailable and excludes the replacement from search and reads.
  - The bridge marks an execution start missing its original executor run ID with `unverified_run_id: true` before adding the display ID. A consistent runtime-internal start ID also gets this flag. Both are excluded from computation receipts. Conflicting session, approval or completion identities produce `runtime_evidence_identity_mismatch` before any public ID substitution.
  - `fusion_api` injects `user_preferences` (`preferred_language`, `plot_format`), enabled `custom_instructions`, `disabled_builtin_skill_ids`, enabled `custom_skills`, and validated `selected_skill_ids` into the runtime `task_context`. The `runtime_started` event record stores only `{ id, name }` summaries for `custom_skills` to avoid bloating persisted event rows.
  - The [Skills Hub](../../services/fusion_api/app/routers/skills.py) and runtime use the [catalog loader](../../services/skill_catalog.py). Each service reads `BIOMNI_KNOW_HOW_DIR` or defaults to [`omics_assistant/skills/library/`](../../omics_assistant/skills/library/).
  - [`SkillRegistry.build_run_view`](../../services/agent_runtime/app/native_agent/skills.py) filters disabled built-ins and adds enabled custom skills for each run. [`build_system_prompt`](../../services/agent_runtime/app/native_agent/prompts.py) includes the user's preferences, instructions and selected skills when applicable.
  - Preserve explicit selection intent when resolving IDs. Report unavailable choices to the owner and keep valid choices in order. An entirely invalid selection must never activate unrelated custom content. The Skills Hub reports a catalog configuration error for duplicate IDs or malformed files.
  - Runtime provenance distinguishes a catalog match, a selected document actually included in the prompt, an on-demand read, and a resource read. For native tool reads, capture the first model input that includes the result. If the budget shortened it, hash the retained fragments in order, excluding headers, notices and resource lists. Keep original document and resource digests, relative resource paths and truncation flags. Exclude private skill bodies from public metadata. Keep the original run snapshot and record subsequent evidence against the same run.
  - A malformed catalog produces a `skill_catalog_error` trace. Private documents remain available. The UI can distinguish this state from an empty catalog using the list response's `catalog_error`.
  - Built-in list and detail records share the same manifest attribution. A matching entry can supply `author`, `version` and `provenance`. The UI uses the detail record's `provenance_status` when a file changes between listing and opening it. Markdown header declarations alone cannot establish a first-party origin.
  - Bind pending approvals to the run's skill versions. Validate the frozen selection before consuming a checkpoint. An incompatible revision returns a conflict and keeps the approval retryable. Unrelated newly installed skills become visible on the next run. Version 2 checkpoints contain the visible IDs and a digest. Only the internal API-to-runtime request carries the frozen documents and bounded resource prefixes. Each snapshot allows 8 MiB of compact UTF-8 JSON and 8 MiB of resource reads in total. A failure preparing a new run before dispatch ends it with an error and releases the session.
  - The runtime validates the received content against the original skill binding on checkpoint recovery. The control plane serializes a new approval request with the preceding decision on the same run.
  - A chat computation receipt links frozen input references, method parameters, execution calls, environment and artifacts to one run. The dossier retains the original environment and records changes reported in later phases of that run. Keep protocol receipts distinct. Dossier verification reports only the independently checked scope. Missing evidence, unrecognized methods and invalid results have separate outcomes.
  - When a checkpoint resumes without a runtime provenance event, the API records a `runtime_provenance` trace with `resumed: true` and `provenance_status: "not_reported"`. The missing stage makes the chat execution receipt incomplete.
  - `governance.chat_execution` keeps document deliveries, public source identifiers, `searches` and `omitted` separately. `METADATA.json.reproducibility` describes execution evidence with `status` and offline verification with `replay_status` (`ready`, `incomplete`, `unsupported`), `replay_scope` and `replay_missing`. A verifier must recompute the named outputs before reporting `verified`.
  - Report and signoff responses include a presentation-only `report.governance` snapshot of the selected run with `analysis_run_id`, contract, manifest, checks, claims and review. Render it only when the active session and report run match. The original signed markdown remains the digest input.
  - Scientific report responses carry `offline_verification_scope` for the selected run. The value names a candidate check (`kaplan_meier/v1`, `clinical_survival_cox_km/cohort_baseline_summary.csv` or `dual_engine_consensus_deg/consensus_metrics.json`) or is null when no check applies. Export checks archive completeness and the offline verifier determines the actual outcome. The display field is excluded from the frozen report and signature.
- **Human review**. `POST /api/v1/sessions/{session_id}/signoff` accepts a completed run with a frozen report owned by the current user. Require nonblank `run_id`, `signer_name`, `signer_role` and an explicit `decision` (`APPROVED_FOR_PUBLICATION`, `APPROVED_WITH_CAVEATS` or `REVISION_REQUESTED`). `review_notes` is optional. Return 422 for invalid input, 404 for unavailable sessions or runs and 409 for repeat writes. The name and role are self-reported.
- **Review digest**. New `signature_hash` values are SHA-256 over compact UTF-8 JSON with sorted keys, unescaped Unicode and fields `session_id`, `run_id`, `signer_name`, `signer_role`, `signed_at`, `review_notes`, `decision` and `markdown_content` (the exact frozen report text before any display notices or review appendix). Display historical digests as stored and mark missing review fields as unrecorded.
- **Governance integrity on artifact deletion**: `DELETE /api/v1/sessions/{session_id}/artifacts/{artifact_id}` returns `409 Conflict` if the session has an active run or if the artifact is protected by a signed `ScientistSignoff` attestation.

## REST / SSE API v1 Namespace & Unified Error Envelope

All control-plane API endpoints are served under `/api/v1/`:

- Auth: `/api/v1/auth/{config,me,session,csrf,login,register,logout,logout-all}`
- Capabilities, Telemetry, Chem & Search: `/api/v1/capabilities` (includes allowlisted `runtime.model_profiles`), `/api/v1/compute/metrics`, `/api/v1/chem/inspect`, `/api/v1/protocols`, `/api/v1/protocols/{protocol_id}/launch`, `/api/v1/search`
  - `executor.python_package_install_available` is true only when the executor reports a working path to the external `uv` installer. The executable path stays inside the executor.
  - `GET /api/v1/capabilities` is private to the signed-in user (`Cache-Control: private, no-store`). `skills.items` contains only names and descriptions of enabled built-ins and that user's enabled custom skills. `skills.count` is the length of this list. The management endpoint retains disabled entries for re-enabling.
  - For configured MCP servers, `tools` and `tool_count` describe the distinct names on the configured allowlist. An explicit empty list reports `[]` and `0`. With unrestricted access both fields are omitted because discovery has not run.
- Preferences & Skills Hub: `/api/v1/preferences` (`theme_mode`: `'paper' | 'slate'`, `color_scheme`: `'light' | 'dark'`), `/api/v1/instructions`, `/api/v1/instructions/{instruction_id}`, `/api/v1/skills`, `/api/v1/skills/builtin/{skill_id}`, `/api/v1/skills/{skill_id}`
- Projects, Study Hub, Shared Drive & Templates: `/api/v1/projects`, `/api/v1/projects/{project_id}`, `/api/v1/projects/{project_id}/overview`, `/api/v1/projects/{project_id}/study-preflight`, `/api/v1/projects/{project_id}/tasks`, `/api/v1/projects/{project_id}/packages{,/stream}`, `/api/v1/projects/{project_id}/memories`, `/api/v1/projects/{project_id}/files{,/upload,/save-from-session,/{file_id}/{preview,content},/{file_id}}`, `/api/v1/templates`, `/api/v1/templates/{template_id}`
- Sessions & Streaming: `/api/v1/sessions`, `/api/v1/sessions/{session_id}`, `/projection`, `/events`, `/traces`, `/notes`, `/fork`, `/duplicate`, `/follow-ups`, `/messages/{message_index}/feedback`, `/compact`, `/load-example`, `/files`, `/files/upload`, `/files/import-from-project`, `/files/{file_id}/{preview,table,content}`, `/artifacts`, `/artifacts/tree`, `/artifacts/{artifact_id}/{preview,table,content}`, `/plan`, `/tasks`, `/tasks/{task_id}`, `/runs`, `/runs/{run_id}`, `/runs/{run_id}/stream` (SSE), `/runs/{run_id}/cancel`, `/plan-approval`, `/runs/{run_id}/plan-approval`, `/messages` (SSE; accepts optional `model_profile_id`, rejects client `base_url`/`api_key` overrides with `422`)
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
