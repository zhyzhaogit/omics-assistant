import json
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.stats import false_discovery_control, ttest_ind


def pseudobulk_de(counts, obs, cond_col, donor_col):
    if not counts.columns.equals(obs.index):
        raise ValueError("Filtered cells and metadata are misaligned")
    donors = obs[[donor_col, cond_col]].drop_duplicates()
    replication = donors.groupby(cond_col).size()
    if donors.eq("").any().any() or donors[donor_col].duplicated().any() or len(replication) != 2 or replication.min() < 2:
        raise ValueError("Two independent donor groups with replication are required")
    pb_counts = counts.T.groupby(obs[donor_col]).sum().T
    pb_cond = donors.set_index(donor_col).loc[pb_counts.columns, cond_col]
    libraries = pb_counts.sum(axis=0).values
    # Integer aggregation can wrap to a positive value. Cross-check against floating-point cell totals.
    cell_totals = pd.Series(counts.values.sum(axis=0, dtype=float), index=obs.index)
    donor_totals = cell_totals.groupby(obs[donor_col]).sum().loc[pb_counts.columns]
    if not np.isfinite(libraries).all() or (libraries <= 0).any() or not np.allclose(libraries, donor_totals):
        raise ValueError("Invalid donor pseudobulk counts or library sizes")
    expr = np.log2(pb_counts.values / libraries * 1e6 + 1.0)
    cond_levels = sorted(pb_cond.unique())
    m_a = (pb_cond == cond_levels[1]).values
    m_b = (pb_cond == cond_levels[0]).values

    group_a, group_b = expr[:, m_a], expr[:, m_b]
    # Keep genes without observable variation in either group in the BH family at p=1.
    testable = (np.ptp(group_a, axis=1) > 0) & (np.ptp(group_b, axis=1) > 0)
    pvalues = np.ones(len(expr))
    if testable.any():
        test = ttest_ind(group_a[testable], group_b[testable], axis=1, equal_var=False, alternative="two-sided")
        if not np.isfinite(test.pvalue).all():
            raise ValueError("Welch test returned non-finite p-values")
        pvalues[testable] = test.pvalue

    res = pd.DataFrame(
        {
            "gene": counts.index.astype(str),
            "log2FoldChange": group_a.mean(axis=1) - group_b.mean(axis=1),
            "pvalue": pvalues,
            "padj": false_discovery_control(pvalues, method="bh"),
        }
    ).sort_values("pvalue")
    res.attrs["tested_genes"] = int(testable.sum())
    return res, cond_levels


if not globals().get("__package__"):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    params = json.loads(Path(".protocol_params.json").read_text(encoding="utf-8"))
    cond_col = params["condition_col"]
    donor_col = params["donor_col"]

    counts = pd.read_csv("results/scrna_filtered_counts.csv", dtype=str, keep_default_na=False)
    counts = counts.set_index(counts.columns[0]).apply(pd.to_numeric)
    obs = pd.read_csv("results/scrna_filtered_obs.csv", dtype=str, keep_default_na=False)
    obs = obs.set_index(obs.columns[0])

    res, cond_levels = pseudobulk_de(counts, obs, cond_col, donor_col)
    res.to_csv("results/scrna_pseudobulk_de_results.csv", index=False)

    lib = np.maximum(counts.sum(axis=0).values, 1.0)
    log_norm = np.log1p((counts.values / lib) * 1e4)
    centered = log_norm - log_norm.mean(axis=1, keepdims=True)
    u, s, vt = np.linalg.svd(centered.T, full_matrices=False)
    pc1, pc2 = u[:, 0] * s[0], (u[:, 1] * s[1] if u.shape[1] > 1 else np.zeros(len(obs)))

    fig, ax = plt.subplots(figsize=(6.8, 4.8), dpi=160)
    for lvl, color in zip(cond_levels, ["#0E5A4D", "#D97706"], strict=True):
        m = (obs[cond_col].astype(str) == lvl).values
        ax.scatter(pc1[m], pc2[m], s=32, alpha=0.82, label=lvl, color=color)
    ax.set_xlabel("PC1")
    ax.set_ylabel("PC2")
    ax.set_title("scRNA-seq Quality-Filtered Single-Cell Embedding")
    ax.legend(frameon=False, fontsize=8)
    fig.tight_layout()
    fig.savefig("results/scrna_embedding_qc.png")
    plt.close(fig)
    bh_hits = res["padj"] < 0.05
    report_hits = bh_hits & (res["log2FoldChange"].abs() >= 1)
    tested = res.attrs["tested_genes"]
    print(
        f"Donor pseudobulk log2(CPM+1), two-sided Welch t-test ({cond_levels[1]} vs {cond_levels[0]}): "
        f"tested {tested}/{len(res)} genes; "
        f"{len(res) - tested} with zero within-group variation in at least one group retained at p=1 for BH. "
        f"{int(bh_hits.sum())} genes with BH-adjusted p < 0.05; "
        f"{int(report_hits.sum())} of these also meet |log2FC| >= 1."
    )
