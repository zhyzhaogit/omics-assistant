# Biomni Fusion Acceptance Report — 2026-05-19

## Verdict

**Status: release-candidate ready for shadow usage.**

The Fusion stack is executable as a product shell around the preserved Biomni A1/Python runtime. The current validation covers the Fusion API, Biomni runtime shadow service, Python executor, R executor, React dashboard, durable sessions/runs/events, file upload, per-message attachments, traces, artifacts, replay smoke, deletion semantics, and browser console cleanliness.

Legacy Gradio remains available on port `7860` as a rollback path. The shadow services are separate and currently healthy on ports `8002`, `8001`, `8010`, and `8011`.

## Prompt-to-artifact checklist

| Requirement / gate | Concrete artifact or evidence | Result |
|---|---|---|
| Preserve Biomni A1/runtime and avoid replacing it with biomni-lite TS agent | Fusion runtime still uses `biomni/agent/runtime_adapter.py`, `runtime_factory.py`, `runtime_client.py`, and shadow service `services/biomni_runtime/app/main.py`; no TS agent replacement was introduced | Pass |
| Product shell with API/runtime/executor separation | Running containers: `biomni-fusion-api-shadow`, `biomni-runtime-shadow`, `biomni-executor-shadow`, `biomni-executor-r-base-shadow` | Pass |
| Shadow deployment without breaking Gradio rollback | `docker ps` shows Fusion shadow services on `8002/8001/8010/8011`; legacy `biomni` remains on `7860` | Pass |
| React dashboard can load and operate | Browser smoke and `smoke_stack --full-product` passed; Playwright opened `http://127.0.0.1:8002/app` | Pass |
| Project/task/session workflow | Acceptance workflow created `acceptance-project-1779153331`, `acceptance-session-1779153331`; task visible before deletion | Pass |
| File upload | Acceptance workflow uploaded `uploads/acceptance.csv`, `size_bytes=26`; projection persisted one file | Pass |
| Explicit per-message attachment behavior | Acceptance workflow emitted `Input files attached.` only when `files=[uploaded.path]` was sent; composer implementation uses `pendingMessageFiles` and clears them after submit | Pass |
| Python execution through Fusion | Acceptance workflow sent `使用python计算2+4`; SSE final answer was `6`; direct Python trace present | Pass |
| Python executor service | Direct `/execute` on `8010` returned stdout `6`, exit code `0`, profile `python-general` | Pass |
| R executor service | Direct `/execute` on `8011` returned stdout `6`, exit code `0`, profile `r-base` | Pass |
| Trace UX | Trace panel supports default collapsed traces, `Copy traces`, `Expand all`, `Collapse all`; browser console reported 0 errors/warnings | Pass |
| Durable projection/reload state | Acceptance workflow projection had `message_count >= 2`, file count `1`, and run count `1`; browser reload smoke in `smoke_stack` passed | Pass |
| Delete semantics | Acceptance workflow: delete session `204`, repeated delete `404`, delete project `204` | Pass |
| Frontend quality gates | `npm run typecheck` passed; `npm run build` passed | Pass |
| Backend/test quality gates | Full regression passed: `499 passed in 65.39s` | Pass |
| Docker/browser smoke | `smoke_stack --full-product` passed with all booleans true | Pass |
| Browser console cleanliness | Playwright console check: `Total messages: 0 (Errors: 0, Warnings: 0)` | Pass |

## Validation commands and evidence

### Git state

```text
$ cd /home/zzy/biomni/src && git status --short
# clean

$ git log --oneline -5
3a30522 Wire composer attachment upload
5d1b615 Send only explicit message attachments
8477f86 Add trace toolbar controls
7a727e8 Clarify direct executor observability
28928f1 Route simple Python calculations through executor
```

### Full regression

```text
$ cd /home/zzy/biomni/src
$ uv run --offline --with pytest --with fastapi --with httpx --with playwright \
  --with langchain-openai --with langchain-anthropic --with langgraph \
  --with pandas --with gradio python -m pytest tests -q

499 passed in 65.39s (0:01:05)
```

### Frontend build gates

```text
$ cd /home/zzy/biomni/src/services/fusion_web
$ npm run typecheck
# passed

$ npm run build
# vite build passed, 1875 modules transformed
```

### Docker health

```text
$ cd /home/zzy/biomni
$ docker compose -f docker-compose.fusion.yml ps

biomni-fusion-api-shadow        running healthy  8002
biomni-runtime-shadow           running healthy  8001
biomni-executor-shadow          running healthy  8010
biomni-executor-r-base-shadow   running healthy  8011
```

```text
$ curl -fsS http://127.0.0.1:8002/health
{"status":"ok","service":"biomni-fusion-api"}

$ curl -fsS http://127.0.0.1:8001/health
{"status":"ok","service":"biomni-runtime"}

$ curl -fsS http://127.0.0.1:8010/health
{"status":"ok","service":"biomni-executor"}

$ curl -fsS http://127.0.0.1:8011/health
{"status":"ok","service":"biomni-executor"}
```

### Full product smoke

```text
$ cd /home/zzy/biomni/src
$ uv run --offline --with playwright --with fastapi --with httpx \
  python -m services.fusion_api.app.smoke_stack \
  --fusion-url http://127.0.0.1:8002 \
  --executor-url http://127.0.0.1:8010 \
  --r-base-url http://127.0.0.1:8011 \
  --workspace-root /home/zzy/biomni/workspace \
  --full-product

{
  "fusion_upload_ok": true,
  "executor_ok": true,
  "executor_stream_ok": true,
  "r_base_executor_ok": true,
  "fusion_sse_ok": true,
  "fusion_artifact_ok": true,
  "fusion_ui_ok": true
}
```

### Real workflow acceptance test

The API-level workflow was run with `/tmp/biomni_acceptance_workflow.py`; summarized result:

```json
{
  "project_id": "acceptance-project-1779153331",
  "session_id": "acceptance-session-1779153331",
  "uploaded_file": "uploads/acceptance.csv",
  "fusion_event_types": [
    "trace",
    "trace",
    "trace",
    "trace",
    "tool_call_started",
    "execution_started",
    "execution_stdout",
    "execution_completed",
    "tool_result",
    "final_answer",
    "done"
  ],
  "fusion_final_answers": ["6"],
  "python_executor_stdout": "6",
  "r_executor_stdout": "6",
  "delete_session_status": 204,
  "delete_session_repeat_status": 404,
  "delete_project_status": 204,
  "ok": true
}
```

Detailed checks all passed:

```json
{
  "fusion_final_answer_is_6": true,
  "input_files_trace_present_for_explicit_attachment": true,
  "direct_python_trace_present": true,
  "runs_created": true,
  "projection_persisted_messages": true,
  "projection_persisted_file": true,
  "project_task_visible": true,
  "python_executor_ok": true,
  "r_executor_ok": true,
  "delete_session_204": true,
  "delete_session_repeat_404": true,
  "delete_project_204": true
}
```

### Browser manual smoke

Playwright was used against `http://127.0.0.1:8002/app` to verify:

- app loads;
- composer `Attach file` opens a file picker;
- uploaded CSV appears as a pending attachment;
- sending `使用python计算2+4` returns final answer `6`;
- traces show `Input files attached.` for explicit attachment and `Direct Python calculation route selected.` for direct executor routing;
- console has no warnings or errors.

Console evidence:

```text
Total messages: 0 (Errors: 0, Warnings: 0)
```

## Recently fixed defects

| Commit | Fix |
|---|---|
| `7a727e8` | Direct Python executor no longer emits misleading `Biomni A1 is thinking.` trace; generator close warning fixed |
| `8477f86` | Trace panel now has copy / expand all / collapse all controls |
| `5d1b615` | Cloud files are not attached to every message; only explicit pending attachments are sent |
| `3a30522` | Composer attachment button now opens a real file picker; browser smoke selector conflict fixed |

## Known non-blocking limitations

These are not current acceptance blockers, but they should guide the next development cycle:

1. **Large biomedical workloads were not run in this acceptance pass.** The pass validates product plumbing, executor boundaries, persistence, and UI behavior with small deterministic workloads.
2. **A1 plan approval resume remains a product-extension area.** The current platform persists and displays plan approval state; deeper A1 pause/resume semantics should remain a future tested phase.
3. **R package profiles are intentionally minimal.** `r-base` is healthy and executable; per-omics R images/package profiles should be added as versioned executor profiles.
4. **Docker image cleanup was not performed.** The user explicitly deferred Docker cleanup earlier.
5. **Authentication/authorization is not part of this shadow acceptance.** Add auth before external or multi-user production exposure.

## Recommended next step

Create a release candidate tag after user review, for example:

```bash
cd /home/zzy/biomni/src
git tag fusion-shadow-rc1
git push origin zzy-dev --tags
```

Do not push or tag automatically unless release ownership is confirmed.
