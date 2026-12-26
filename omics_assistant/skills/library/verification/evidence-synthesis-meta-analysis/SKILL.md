---
name: evidence-synthesis-meta-analysis
description: Review study estimates, pool compatible effects and assess uncertainty and missing evidence.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
---
# Review a study synthesis

Define the comparison, outcome, follow-up time, effect direction and unit.
Check whether multiple rows share participants or controls. Resolve duplicates
and dependencies before assigning weights. Identify any missing or nonpositive
standard errors and list exclusions with reasons.

For each outcome, record the effect measure and the scale used for pooling.
Mean differences require comparable units. Pool ratio measures on a log scale
and transform the estimate and interval together for presentation. Check that
intervals and standard errors agree with the stated confidence level.

State the model and the reason for choosing it. For an inverse-variance
random-effects analysis, weight each independent estimate by the reciprocal of
its sampling variance plus the estimated between-study variance. Document the
estimator for that variance and the method for constructing the interval.
Report the contributing study count, estimate, confidence interval, tau squared
and I squared. Compare the pooled value and direction against the forest plot.
Describe influential studies and clinically meaningful variation.

Assess missing evidence using registrations, protocols and reported outcomes
where available. With fewer than ten independent studies, flag the low power
of funnel-asymmetry tests and omit formal testing. Also check the spread of
standard errors in larger sets. Heterogeneity can produce small-study effects.
Leave publication bias unresolved when the evidence is insufficient.

Method references

- Cochrane Handbook, chapter 10, sections 10.3 and 10.10 on weighting and heterogeneity.
- Cochrane Handbook, chapter 13, section 13.3 on small-study effects and missing evidence.
