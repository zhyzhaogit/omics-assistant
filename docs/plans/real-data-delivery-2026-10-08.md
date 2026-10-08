# Real-data delivery acceptance — 2026-10-08

## Target and limits

Move from synthetic acceptance to two documented public datasets: raw RNA-seq
counts and continuous metabolomics abundance. Upload only cleaned inputs and
necessary sample metadata; independent reference calculations stay private.
Use existing environments/images and the configured real model. No installation,
model configuration change, production deployment, schema expansion or new
workflow platform. Preserve raw downloads, prior results and task history.

## Bounded cleanup plan (before code)

1. **Temporary output boundary:** add one explicit internal `.scratch/` workspace
   directory for verification/intermediates. Prefer `tempfile.TemporaryDirectory`
   for automatic cleanup. Do not publish or list this internal directory as
   analysis inputs or results; retain ordinary output discovery and flexible
   `results/<task>/` organization. Do not blacklist `_repro_check`, every hidden
   directory, or legitimate filenames. Lock adapter/API boundaries with failing
   tests before edits and tell A1 to keep verification files outside results.
2. **Truthful plan display:** group existing run-scoped todo IDs using existing run
   records. Show the current/latest plan separately from collapsed history.
   Keep stopped/failed and earlier completed runs identifiable. Never delete old
   steps or turn pending steps into completed merely because a run ended.
   Cover stop→retry, partial completion and refreshed projections first.
3. No compatibility layer or masking fallback is needed in these scopes. Reject
   internal scratch artifact sources rather than disguising them as results;
   retain confirmed execution errors and incomplete plan states.

## Real acceptance

- Dataset selection gate: official source, documented treatment/controls,
  independent replication/design, abundance/count scale, public-use provenance,
  exact download hash and any predeclared subset/transformation. If these facts
  cannot be verified, choose another source rather than inventing them.
- Browser journey: new project → upload matrix → minimal natural request →
  necessary clarification/metadata → actual executor → final files/figure/script.
  Follow up once and verify old artifacts and plan history survive refresh.
- Independent checks: input identity, correct contrast/design/scale, missing-data
  handling, complete rows, finite valid statistics, appropriate correction,
  credible reference concordance and script reproduction in a fresh directory.
  A negative result is acceptable; unavailable method/configuration is a failure
  or blocker, not a synthetic replacement.
- Save acquisition/checker commands and sanitized source manifests for reuse,
  not downloaded public datasets or credentials in Git.

## Stop condition

Finish this bounded slice with PASS/FAIL/BLOCKED evidence per case, independent
review, targeted then broad tests/typecheck/build/static checks and cohesive Git
commits (no push). Shut down the exact isolated development stack and Chrome;
verify no project processes/listeners and `restart: no`. Do not start expanding
additional omics or polishing unrelated UI after the acceptance matrix is done.
