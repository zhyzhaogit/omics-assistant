# Workflow reliability optimization

## Boundary

Keep the existing Web → Fusion → A1/runtime → executor product path. No new
dependencies, workflow framework, mandatory research forms, or production-stack
changes. Keep LAN access and manual startup. Do not start project services or
call external models during this work. Preserve the inherited work in baseline
commit `649d15b`; make subsequent changes in reviewable commits.

## Behavior locks and ordered changes

1. **Truthful previews:** focus on the reachable ArtifactTree → Volcano → gene
   expression card path. Regression-test empty/failed data, gene/session changes,
   partial previews, and raw versus adjusted p-values. Remove masking benchmark
   fallbacks from real results. Explicit demo fixtures may remain demo-only.
2. **Execution lifecycle:** test unexpected failures, one active run per session,
   run identity propagation, cancellation, timeouts and per-run generation
   budgets. Preserve iterative Python variables without executing model code
   inside the executor API process: a session-scoped child process with simple
   IPC, killed together with descendants on cancellation/hard timeout. Explicitly
   report namespace reset; do not serialize arbitrary Python state.
3. **Result lineage:** finalize only outputs produced by the current run; capture
   actual execution evidence and preserve old result versions. Reuse existing
   storage/events rather than adding a second state machine or registry.
4. **Capability honesty and docs:** unreachable executors are unknown/unavailable,
   not inferred from Fusion host binaries. Describe the actual architecture,
   limits, commands and experimental scientific coverage.

## Fallback classification

- Benchmark/synthetic data on real-result failure: masking fallback; remove.
- Raw p-value treated as FDR or missing statistic assigned a threshold: masking
   fallback; keep semantics explicit or decline specialized visualization.
- Local binary discovery advertised as remote readiness: masking fallback;
   report missing evidence.
- Runtime-session reconstruction from persisted history: grounded recovery;
   retain and test. It does not recover arbitrary in-memory analysis variables.
- Production rollback/legacy-shadow bridge: required operational boundary;
   retain unchanged.

## Verification and stop condition

Add failing targeted tests before fixes; run focused tests, the offline Python
suite, frontend tests/typecheck/build, changed-file Ruff and diff checks. Keep
writer and reviewer passes separate. Verify project ports remain closed and
restart policy stays `no`. Stop when the selected defects have regression
coverage, checks pass (or pre-existing gaps are explicitly documented), commits
are complete, and remaining risks are recorded. Closed ports are a no-start
side-effect check, not a LAN availability test. Do not claim that all possible
optimizations or all omics workflows have been validated.
