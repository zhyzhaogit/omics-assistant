# Biomni Fusion Platform Whitepaper

## Product direction

Biomni Fusion is a multi-omics agent cockpit, not a replacement for the existing Biomni runtime. Biomni A1 / Python runtime remains the biomedical agent. The Fusion platform wraps it with product-grade event streaming, state persistence, execution isolation, artifact discovery, replay, and a high-density scientific UI.

## Non-negotiable boundaries

- Do not replace A1 with a TypeScript agent.
- Do not rewrite `a1.py` as part of UI or platform shell work.
- Preserve Biomni A1/go_stream, data lake access, Python/R/Bash tools, report generation, and current biomedical execution route.
- Fusion API is the control plane for sessions, messages, files, artifacts, traces, runs, replay, plan approval, and browser-facing SSE.
- Executor service is the workspace-scoped execution boundary for Python, Bash, R, and profile-specific runners.
- The data lake is read-only; only workspace roots are writable.
- Browser clients talk to Fusion API only. Runtime and executor remain internal services.

## Runtime architecture

```text
React Fusion Web
  -> HTTP/fetch SSE
Fusion API control plane
  -> internal runtime stream
Biomni Runtime service
  -> A1/go_stream adapter
Executor service/profile runners
  -> workspace-scoped code execution
```

The LLM loop remains tool-augmented and A1-led. Fusion makes state explicit around that loop by recording durable events and mapping them into UI reducers.

## Double-track streaming model

The browser receives a single ordered SSE stream from Fusion API, but events represent two tracks:

1. Main LLM track: assistant tokens, tool calls, final answers, done/error.
2. Platform bypass track: executor stdout/stderr, execution completion, artifact discovery, failure convergence, and other logs emitted while the LLM is blocked on a tool result.

Fusion API remains responsible for assigning ordered event sequence numbers before persistence and replay.

## Artifact model

Artifacts can arrive from explicit `artifact_created` runtime events or from platform workspace discovery. Discovery must be workspace-root constrained, deduplicated, and safe against path traversal. Session/task deletion must not delete workspace physical files unless a future destructive cleanup workflow is explicitly approved.

## UI design philosophy

The UI is light-first, high-density, and scientific:

- `#F8FAFC` app background, white panels, slate borders.
- No heavy shadows; prefer 1px dividers.
- Primary text uses slate-900; secondary text should remain readable around slate-500/slate-600.
- Logs, IDs, timestamps, JSON payloads, and code use monospace.
- Traces are collapsed by default but count-badged, copyable, expandable, and auto-revealed on focus/error.
- Plan state and artifacts are driven by typed events, not by parsing natural language.

## Migration rule

Every new platform feature must preserve existing A1/Fusion API/executor contracts until a replacement path is tested with targeted tests, full regression, Docker smoke, and browser smoke.
