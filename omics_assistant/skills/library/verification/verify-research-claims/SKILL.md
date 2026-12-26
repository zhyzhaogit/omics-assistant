---
name: verify-research-claims
description: 科研主张与引用核查。Check reported claims against primary sources and flag unsupported conclusions.
license: Apache-2.0
version: 1.1.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 待核查结论与可追溯的原始资料或文献标识
aliases: 核查结论,核实结论,引用核验,核对原文,核实引用,文献溯源,原始出处,原文证据,证据不足,因果结论,verify claims,claim verification,fact check,unsupported conclusions,primary sources,check citations,source verification,overstated conclusions,核验证据,断言,原始证据,资料不足,文献核实,research assertions,primary evidence,verify citations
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
