# Minimal Bulk RNA-seq Example Dataset

A lightweight 20-gene × 6-sample raw count matrix (`counts.csv`) paired with balanced experimental metadata (`metadata.csv`) for quick end-to-end smoke testing in **Omics Assistant**.

## Files

- `counts.csv`: integer raw read counts across `ctrl_1`–`ctrl_3` and `treat_1`–`treat_3`.
  - Expect upregulated interferon-stimulated genes (`ISG15`, `MX1`, `IFIT1`, `OAS1`, `STAT1`, `CXCL10`, `IRF7`, `RSAD2`).
  - Expect downregulated fibrotic markers (`COL1A1`, `FN1`, `ACTA2`, `TGFB1`).
  - Stable housekeeping genes (`GAPDH`, `ACTB`, `RPL13A`, `B2M`, `HPRT1`, `TBP`, `UBC`, `PPIA`).
- `metadata.csv`: sample annotations (`sample`, `condition`, `batch`) with balanced pairing (`B1`, `B2`, `B3`) across `control` and `treated`.

## Suggested Prompt

Upload both `counts.csv` and `metadata.csv`, then ask:

> Run a differential expression analysis comparing `treated` vs `control` (accounting for `batch` if appropriate), produce an FDR-adjusted summary table (`de_results.csv`), a volcano plot, and summarize the top up- and down-regulated genes.
