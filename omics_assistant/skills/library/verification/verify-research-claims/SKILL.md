---
name: verify-research-claims
description: Check reported claims against primary sources and flag unsupported conclusions.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
---
# Verify research claims

Pick the claims that change the conclusion. For each, record the exact claim,
the primary source identifier and version, and the table, figure or passage
that bears on it. Mark inaccessible sources as unverified.

Check the population, comparison, endpoint, units and time window against the
source. Recompute reported percentages from numerators and denominators when
available. Record both values if rounding cannot explain a discrepancy.

Return a table with claim, source location, check performed, verdict and
corrected wording. Use supported, contradicted or unresolved. Keep causal
language only when the design and evidence support it.
