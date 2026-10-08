#!/usr/bin/env python3
"""Check a delivered paired-airway result directory independently.

This validates output math and structure, then compares reported effect estimates
with a label-free median-ratio normalization plus within-donor log-ratio estimate.
It does not call application code or PyDESeq2.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import pathlib

import numpy as np
import pandas as pd


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def sha256(path: pathlib.Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def bh_adjust(pvalues: np.ndarray) -> np.ndarray:
    pvalues = np.asarray(pvalues, dtype=float)
    order = np.argsort(pvalues, kind="mergesort")
    ranked = pvalues[order]
    adjusted_ranked = ranked * len(ranked) / np.arange(1, len(ranked) + 1)
    adjusted_ranked = np.minimum.accumulate(adjusted_ranked[::-1])[::-1]
    adjusted_ranked = np.minimum(adjusted_ranked, 1.0)
    adjusted = np.empty_like(adjusted_ranked)
    adjusted[order] = adjusted_ranked
    return adjusted


parser = argparse.ArgumentParser()
parser.add_argument("--inputs", type=pathlib.Path, required=True)
parser.add_argument("--results", type=pathlib.Path, required=True)
args = parser.parse_args()

counts_path = args.inputs / "rna_raw_counts_top2000.csv"
meta_path = args.inputs / "rna_sample_metadata.csv"
counts_file = args.results / "raw_counts_gene_by_sample.csv"
analysis_meta_file = args.results / "analysis_metadata.csv"
require(sha256(counts_path) == sha256(counts_file), "delivered raw count matrix is not byte-identical to frozen input")
require(
    sha256(meta_path) == sha256(analysis_meta_file), "delivered analysis metadata is not byte-identical to frozen input"
)

counts = pd.read_csv(counts_path, index_col="gene_id")
meta = pd.read_csv(meta_path)
results = pd.read_csv(args.results / "de_results.csv")
normalized = pd.read_csv(args.results / "normalized_counts_gene_by_sample.csv", index_col="gene_id")
qc = pd.read_csv(args.results / "sample_qc.csv")
summary = json.loads((args.results / "analysis_summary.json").read_text(encoding="utf-8"))
significant = pd.read_csv(args.results / "significant_genes_padj0.05_abslog2FC1.csv")

samples = list(counts.columns)
require(counts.shape == (2000, 8), f"unexpected counts shape: {counts.shape}")
require(list(meta["sample_id"]) == samples, "metadata/sample orientation mismatch")
require(normalized.shape == (2000, 8) and list(normalized.columns) == samples, "normalized matrix is not gene x sample")
require(normalized.index.equals(counts.index), "normalized matrix gene order mismatch")
require(np.isfinite(normalized.to_numpy()).all() and (normalized.to_numpy() >= 0).all(), "invalid normalized counts")
require(len(results) == 2000 and results["gene_id"].is_unique, "DE table must have exactly 2000 unique genes")
require(set(results["gene_id"]) == set(counts.index), "DE genes differ from the frozen 2000-gene universe")
require(summary["design"] == "~ donor_id + dexamethasone", "reported design is not donor-blocked")
require(summary["contrast"] == "treated_1uM_18h - untreated", "reported contrast direction is wrong")

# Confirm pairing and full rank without relying on the analysis script.
donors = sorted(meta["donor_id"].unique())
pairs = meta.groupby(["donor_id", "dexamethasone"], observed=True).size()
require(len(donors) == 4 and len(pairs) == 8 and (pairs == 1).all(), "metadata is not four complete donor pairs")
design = np.column_stack(
    [np.ones(len(meta))]
    + [(meta["donor_id"] == donor).astype(float).to_numpy() for donor in donors[1:]]
    + [(meta["dexamethasone"] == "treated_1uM_18h").astype(float).to_numpy()]
)
require(np.linalg.matrix_rank(design) == 5, "paired design matrix rank is not five")

# Verify output-level Wald identities and two-sided normal p-values.
finite_wald = results[["log2FoldChange", "lfcSE", "stat", "pvalue"]].notna().all(axis=1)
wald = results.loc[finite_wald]
require((wald["lfcSE"] > 0).all(), "non-positive LFC standard error")
expected_stat = wald["log2FoldChange"].to_numpy() / wald["lfcSE"].to_numpy()
require(np.allclose(wald["stat"], expected_stat, rtol=2e-11, atol=1e-12), "stat != log2FoldChange/lfcSE")
expected_p = np.fromiter(
    (math.erfc(abs(value) / math.sqrt(2.0)) for value in wald["stat"].to_numpy()),
    dtype=float,
    count=len(wald),
)
require(
    np.allclose(wald["pvalue"], expected_p, rtol=2e-10, atol=1e-300), "pvalue != two-sided Wald normal-tail probability"
)

# Independently recompute BH over the finite tested universe.
finite_padj = results["pvalue"].notna()
expected_padj = bh_adjust(results.loc[finite_padj, "pvalue"].to_numpy())
reported_padj = results.loc[finite_padj, "padj"].to_numpy()
require(np.isfinite(reported_padj).all(), "unexpected missing adjusted p-values")
require(
    np.allclose(reported_padj, expected_padj, rtol=2e-10, atol=1e-300), "reported padj is not BH over finite p-values"
)

# Base means and sample QC must match the delivered normalized/raw matrices.
by_gene = results.set_index("gene_id").loc[normalized.index]
require(np.allclose(by_gene["baseMean"], normalized.mean(axis=1), rtol=2e-11, atol=1e-10), "baseMean mismatch")
qc = qc.set_index("sample_id").loc[samples]
require(np.array_equal(qc["raw_library_size"].to_numpy(), counts.sum(axis=0).to_numpy()), "raw library sizes mismatch")
require(
    np.allclose(qc["normalized_library_size"], normalized.sum(axis=0), rtol=2e-11, atol=1e-8),
    "normalized library sizes mismatch",
)

# Verify the threshold table and summary counts exactly.
mask_fdr = results["padj"] < 0.05
mask_effect = results["log2FoldChange"].abs() >= 1.0
mask_both = mask_fdr & mask_effect
expected_sig = results.loc[mask_both].reset_index(drop=True)
require(significant.equals(expected_sig), "significant-gene file is not the exact FDR/effect-size subset")
require(summary["n_padj_lt_0.05"] == int(mask_fdr.sum()), "summary FDR count mismatch")
require(summary["n_padj_lt_0.05_abs_log2FC_ge_1"] == int(mask_both.sum()), "summary joint-threshold count mismatch")
require(
    summary["n_up_padj_lt_0.05_abs_log2FC_ge_1"] == int((mask_both & (results["log2FoldChange"] > 0)).sum()),
    "summary up count mismatch",
)
require(
    summary["n_down_padj_lt_0.05_abs_log2FC_ge_1"] == int((mask_both & (results["log2FoldChange"] < 0)).sum()),
    "summary down count mismatch",
)

# Independent effect-size sanity check.  Size factors use all genes and no labels;
# donor pairing is applied only after normalization.  This does not claim an
# independent inferential p-value; it checks the biological direction/magnitude.
raw = counts.to_numpy(dtype=float)
positive = (raw > 0).all(axis=1)
require(int(positive.sum()) > 1000, "too few all-positive genes for median-ratio normalization")
geomean = np.exp(np.log(raw[positive]).mean(axis=1))
ratios = raw[positive] / geomean[:, None]
size_factors = np.median(ratios, axis=0)
size_factors = size_factors / np.exp(np.log(size_factors).mean())
independent_norm = counts / size_factors

paired_effect = pd.Series(0.0, index=counts.index)
for donor in donors:
    rows = meta.loc[meta["donor_id"] == donor].set_index("dexamethasone")
    untreated = rows.loc["untreated", "sample_id"]
    treated = rows.loc["treated_1uM_18h", "sample_id"]
    paired_effect += np.log2((independent_norm[treated] + 0.5) / (independent_norm[untreated] + 0.5)) / len(donors)

reported_effect = results.set_index("gene_id").loc[counts.index, "log2FoldChange"]
finite_effect = np.isfinite(reported_effect.to_numpy()) & np.isfinite(paired_effect.to_numpy())
reported_values = reported_effect.to_numpy()[finite_effect]
paired_values = paired_effect.to_numpy()[finite_effect]
pearson = float(np.corrcoef(reported_values, paired_values)[0, 1])
reported_ranks = pd.Series(reported_values).rank(method="average").to_numpy()
paired_ranks = pd.Series(paired_values).rank(method="average").to_numpy()
spearman = float(np.corrcoef(reported_ranks, paired_ranks)[0, 1])
strong = finite_effect & (np.abs(reported_effect.to_numpy()) >= 1.0)
sign_concordance = float(
    np.mean(np.sign(reported_effect.to_numpy()[strong]) == np.sign(paired_effect.to_numpy()[strong]))
)
median_abs_delta = float(
    np.median(np.abs(reported_effect.to_numpy()[finite_effect] - paired_effect.to_numpy()[finite_effect]))
)
require(pearson > 0.90 and spearman > 0.90, "reported effects do not agree with independent paired log-ratio effects")
require(sign_concordance > 0.95, "strong-effect directions do not agree with independent paired log-ratios")

png = (args.results / "volcano_plot.png").read_bytes()
require(png.startswith(b"\x89PNG\r\n\x1a\n") and len(png) > 10_000, "volcano plot is not a nontrivial PNG")

evidence = {
    "status": "PASS",
    "count_orientation": "2000 genes x 8 samples",
    "paired_design": {"donors": 4, "rank": 5, "residual_df": 3},
    "tested_pvalues": int(finite_padj.sum()),
    "wald_rows_checked": int(finite_wald.sum()),
    "bh_rows_checked": int(finite_padj.sum()),
    "fdr_lt_0.05": int(mask_fdr.sum()),
    "fdr_lt_0.05_and_abs_lfc_ge_1": int(mask_both.sum()),
    "independent_effect_check": {
        "method": "label-free median-ratio normalization; mean within-donor log2 ratios",
        "pearson": pearson,
        "spearman": spearman,
        "strong_effect_sign_concordance": sign_concordance,
        "median_absolute_lfc_delta": median_abs_delta,
    },
    "output_sha256": {path.name: sha256(path) for path in sorted(args.results.iterdir()) if path.is_file()},
}
print(json.dumps(evidence, indent=2, sort_keys=True))
