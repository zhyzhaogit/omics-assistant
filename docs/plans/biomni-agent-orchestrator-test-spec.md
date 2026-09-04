# Biomni Agent Orchestrator Test Spec

## Phase 0: runtime observability

### Test: slow runtime emits heartbeat before final answer

Given a Fusion session and a runtime client that blocks longer than the heartbeat interval before yielding `final_answer`, posting a message should stream:

1. initial runtime started trace,
2. at least one `trace` event with `metadata.phase == runtime_heartbeat`,
3. final answer,
4. done.

The persisted run detail must preserve the same order.

### Test: runtime heartbeat does not leak request content or secrets

Heartbeat metadata must include bounded operational fields only: phase, elapsed/idle seconds, and source. It must not echo user prompt, files, tokens, API keys, or executor code.

## Phase 1: minimal orchestrator

### Test: orchestrator controlled CSV task

A controlled task should emit plan events, execute Python, stream stdout, create a CSV artifact, complete all steps, and produce final answer.

## Phase 3: PBMC task acceptance

A PBMC-like task should generate all requested files, explain fallback if real data is unavailable, and leave replayable ordered events.
