---
name: verify-analysis-outputs
description: Reconcile report numbers, exported tables and figures with the inputs and run records.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
---
# Verify analysis outputs

Identify the run and record the input versions, parameters and output paths.
Check that each promised file opens and contains the expected columns or
panels. Mark missing or unreadable files explicitly.

Trace one headline result from the input rows through exclusions, grouping
and aggregation to the exported table. Count distinct units before and after
each join. Investigate duplicate keys or unexpected losses before accepting
a result. Compare the recomputed value with the report at its stated precision.

Return a checklist with expected value, observed value, evidence location
and pass, fail or unverified for each check. List the affected conclusions
and the smallest rerun needed to resolve each failure.
