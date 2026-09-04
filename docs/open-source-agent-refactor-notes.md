# Open-source agent refactor references for Biomni Fusion

Date: 2026-05-15

## Current verified baseline

- Biomni A1/Python remains the biomedical main agent and keeps the current data lake, tool, Python/R/Bash execution route.
- Fusion API/UI already streams event-level progress over SSE: runtime start, model thinking, tool calls/results, artifacts, final answer, failures.
- Browser smoke verified: `http://127.0.0.1:8002/` opens, Enter sends, final answer appears, composer stays visible, stream sticks to bottom, and console has zero warnings/errors.
- Token-level final-answer streaming is guarded behind `BIOMNI_ENABLE_A1_TOKEN_STREAMING=true`; the current custom OpenAI-compatible provider/runtime stalled when forced through LangGraph `messages` mode, so default remains stable graph-step streaming.

## References inspected

### OpenHands

Useful pattern: typed append-only event log plus runtime/action/observation separation.

- OpenHands documents an immutable, type-safe event framework; events act as both memory and integration points for services.
- It separates text messages, tool actions, observations, user rejection, agent errors, conversation state updates, and conversation-level errors.
- Runtime is a dedicated abstraction that receives actions through the event stream, executes bash/IPython/file/browser operations in local/Docker/remote runtimes, and appends observations.

Reference URLs:
- https://docs.openhands.dev/sdk/arch/events
- https://github.com/OpenHands/OpenHands/blob/main/openhands/runtime/README.md

Biomni implication:
- Keep `AgentEvent` as the public contract, but split it internally into durable `MessageEvent`, `ActionEvent`, `ObservationEvent`, `ArtifactEvent`, `StateEvent`, and `RunErrorEvent` tables/classes.
- Executor should become an action-execution service, not hidden inside A1 or Fusion API.

### Dify

Useful pattern: product workflow/run history, node-level tracing, result/detail/tracing views.

- Dify records run history per workflow run.
- The UI separates final result, original input/output/system metadata, and tracing that shows node order, timing, and data flow.
- Node run history exposes last input/output/timing for individual nodes.

Reference URL:
- https://docs.dify.ai/en/use-dify/debug/history-and-logs

Biomni implication:
- Add durable run records and node/step traces even if A1 is still monolithic.
- UI should expose: Result, Detail, Trace, and Artifacts as first-class panes.

### Flowise

Useful pattern: simple SSE event vocabulary and source/metadata events for RAG/agent flows.

- Flowise streams token output as SSE when prediction streaming is enabled.
- It defines event types such as `start`, `token`, `error`, `end`, `metadata`, and `sourceDocuments`.

Reference URL:
- https://docs.flowiseai.com/using-flowise/streaming

Biomni implication:
- Maintain a small external SSE vocabulary, but keep richer internal event metadata.
- Map Biomni events to stable UI categories instead of leaking legacy console text.

### Chainlit

Useful pattern: Step vs Message distinction for agent UI observability.

- Chainlit treats Steps as execution units and Messages as user-facing communication.
- Steps form a tree with input/output, timing, generation metadata, and attached elements.
- Streaming is supported for both messages and steps.

Reference URLs:
- https://docs.chainlit.io/advanced-features/streaming
- https://deepwiki.com/Chainlit/chainlit/4-step-and-message-system

Biomni implication:
- Model UI cards as a tree of steps under an assistant run, not just a flat list.
- Assistant final answer should be a message; retrieval, execution, artifacts, and failures should be steps.

### LangGraph streaming

Useful pattern: explicit stream projections and provider-aware token streaming.

- LangGraph stream modes include `values`, `updates`, `messages`, `custom`, `checkpoints`, `tasks`, and `debug`.
- `messages` emits LLM token chunks with metadata; `values` emits graph state after each step.
- Newer docs recommend event streaming / typed projections for new applications.

Reference URL:
- https://docs.langchain.com/oss/python/langgraph/streaming

Biomni implication:
- Continue using `values` by default for stable A1 step streaming.
- Use `messages` only behind provider-specific smoke tests or a custom wrapper that can time out and fall back safely.

## Refactor decision

Do not do a big-bang rewrite. Do a staged strangler refactor.

Reason:
- Biomni's differentiator is the existing biomedical A1/data-lake/tools route, not the web shell.
- A full rewrite risks breaking biomedical execution and the 11GB environment assumptions.
- The current Fusion API boundary is already the correct seam for gradual replacement.

Recommended architecture target:

```text
Web UI
  -> Fusion API
      -> Event Store + Session Store + Artifact Store
      -> Biomni Runtime Service
          -> A1 Adapter (current)
          -> Future Planner/Retriever/Reporter modules
      -> Executor Service
          -> Python/R/Bash sandbox, workspace, timeout, artifacts
```

## Concrete next refactor stages

### Stage 1 — Durable event/run store

- Introduce `RunRecord`, `StepRecord`, and `EventRecord` persistence in Fusion API.
- Keep in-memory implementation first for tests; later swap to SQLite/Postgres.
- Acceptance: replay and traces reconstruct the same UI without calling runtime.

### Stage 2 — Step tree projection

- Convert flat UI events into a step tree projection:
  - assistant run
    - retrieval step(s)
    - tool/action step(s)
    - executor observation(s)
    - artifact step(s)
    - final message
- Acceptance: no legacy console headers; each tool call has start/end/error timing.

### Stage 3 — Executor action protocol

- Replace ad-hoc `legacy_execute` forwarding with an explicit action schema:
  - `action_id`, `language`, `code`, `workspace`, `timeout`, `created_by_event_id`.
- Acceptance: Python/R/Bash execution can be tested independently and replayed as observations.

### Stage 4 — A1 decomposition behind the same adapter

- Extract retrieval, prompt generation, execution parsing, report generation as internal modules.
- Keep `A1.go_stream` behavior compatible until module tests cover each extracted piece.
- Acceptance: old A1 route and new modular route produce equivalent high-level `AgentEvent`s for golden fixtures.

### Stage 5 — Provider-safe token streaming

- Keep `BIOMNI_ENABLE_A1_TOKEN_STREAMING=false` by default.
- Add provider smoke tests that must prove `assistant_delta` chunks arrive before `final_answer` without timeout.
- Acceptance: only enable for providers/models that pass live streaming checks.

## What not to copy

- Do not replace A1 with Flowise/Dify/LangGraph template agents.
- Do not import a large external product framework into the runtime path.
- Do not make the UI depend on raw provider tokens; always render typed Biomni events.
- Do not move Python/R/Bash execution back into the web API process.
