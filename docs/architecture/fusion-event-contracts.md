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

## EnterPlanMode / ExitPlanMode & Real HITL Interrupt / Edit-and-Resume

`POST /api/v1/sessions/{session_id}/messages` accepts an optional `execution_mode`:

```ts
type ExecutionMode = 'run' | 'plan'; // default: 'run'
```

- In `run` mode, execution proceeds automatically unless A1 emits an explicit `EnterPlanMode` checkpoint for genuine statistical or experimental-design ambiguity.
- In `plan` mode, lightweight read-only data inspection (reading headers, shapes, missing values, group counts/crosstabs) runs automatically without interrupting. Before heavy computation, statistical modeling, plotting, or writing deliverables, A1 emits `enter_plan_mode` and genuinely suspends in-place on a per-run checkpoint gate.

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
- `POST /api/v1/sessions/{session_id}/runs/{run_id}/cancel` immediately wakes the suspended checkpoint gate, terminates the run cleanly, and transitions both the run and pending approval to `cancelled`.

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
    - `resumed`: boolean (`true` when a live suspended runtime run was woken in-place)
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

- On `approve`: wakes the suspended A1 checkpoint in-place, transitions run status back to `running`, and continues execution on the same run & SSE stream.
- On `edit_and_resume`: injects `feedback` into the suspended A1 conversation state, wakes the checkpoint in-place, transitions run status back to `running`, and continues execution on the same run & SSE stream.
- On `reject`: wakes the suspended checkpoint cleanly, marks the approval `rejected`, transitions the suspended run to `cancelled`, and emits terminal `done` (`ok: false, rejected: true`) without raising a runtime error.
- On checkpoint timeout (`BIOMNI_PLAN_APPROVAL_TIMEOUT_SECONDS`): marks the approval `expired`, emits `error` (`error_code: "plan_approval_timeout"`), and fails the run cleanly without leaking threads/tasks.

### Phase 2 HITL Package Install Approval (`RequestPackageInstall`)

When A1 needs a missing Python or R package in the current project's isolated overlay environment, it MUST NOT run `pip install`, `uv pip install`, `conda install`, `install.packages()`, or `BiocManager::install()` inside `<execute>`. Instead it emits a structured control-plane tool call by itself:

```xml
<tool_call>{"name":"RequestPackageInstall","arguments":{"ecosystem":"python","packages":["pkg1"],"reason":"...","source":"pypi"}}</tool_call>
```

- `ecosystem`: `'python' | 'r'`
- `packages`: non-empty list of at most 20 specs matching strict PEP 508 (Python) or CRAN/Bioconductor (R) regexes (no leading `-`, URLs, paths, whitespace, or shell metacharacters).
- `source`: optional `'pypi'` (Python) or `'cran' | 'bioconductor'` (R).
- `reason`: optional rationale string.

The runtime reuses the existing `enter_plan_mode` event (with `approval_kind: 'package_install'` and `package_request`) and `PlanApprovalGate` / `POST /api/v1/sessions/{session_id}/runs/{run_id}/plan-approval`:

- **`approve`**: routes A1 to the `install_packages` LangGraph node on the SAME run and SSE stream:
  1. Emits `trace` (`metadata.phase = 'package_install_started'`, `approval_id`, `ecosystem`, `packages`, `env_id`) **before** the blocking install call starts.
  2. Calls executor `POST /envs/{env_id}/packages` and invokes the runtime provenance refresh hook.
  3. Emits `trace` (`metadata.phase = 'package_install_completed'`, `approval_id`, `ecosystem`, `packages`, `env_id`, `ok`, `installed`, `duration_seconds`, `error`) once finished.
  4. Feeds a concise installation summary (or failure/stderr) back into `generate` so A1 resumes in-place and continues its analysis.
- **`edit_and_resume`**: does **not** install unapproved packages; feeds user instructions back into `generate`.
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

During long `PlanApprovalGate.wait` pauses or slow upstream LLM calls, `biomni_runtime` emits standard SSE comment heartbeats (`: keepalive\n\n`, default every 25s via `BIOMNI_RUNTIME_SSE_KEEPALIVE_SECONDS`). Clients ignore comment lines per the SSE specification.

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
  - `fusion_api` injects `user_preferences` (`preferred_language`, `plot_format`), enabled `custom_instructions`, `disabled_builtin_skill_ids`, enabled `custom_skills`, and validated `selected_skill_ids` into the runtime `task_context`. The `runtime_started` event record stores only `{ id, name }` summaries for `custom_skills` to avoid bloating persisted event rows.
  - `services/biomni_runtime/app/native_agent/` (`SkillRegistry.build_run_view` + `build_system_prompt`) applies per-run skill filtering non-destructively (immutable per-run `RunSkillView`, never mutating shared base docs) and appends `[User Preferences & Custom Instructions]` when non-default preferences, enabled instructions, or selected skills are present.
- **Governance integrity on artifact deletion**: `DELETE /api/v1/sessions/{session_id}/artifacts/{artifact_id}` returns `409 Conflict` if the session has an active run or if the artifact is protected by a signed `ScientistSignoff` attestation.

## REST / SSE API v1 Namespace & Unified Error Envelope

All control-plane API endpoints are served under `/api/v1/`:

- Auth: `/api/v1/auth/{config,me,session,csrf,login,register,logout,logout-all}`
- Capabilities, Telemetry, Chem & Search: `/api/v1/capabilities` (includes allowlisted `runtime.model_profiles`), `/api/v1/compute/metrics`, `/api/v1/chem/inspect`, `/api/v1/protocols`, `/api/v1/protocols/{protocol_id}/launch`, `/api/v1/search`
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
