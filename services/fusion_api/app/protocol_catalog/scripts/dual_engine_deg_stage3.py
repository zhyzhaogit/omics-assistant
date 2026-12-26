import json
from pathlib import Path
import numpy as np
import pandas as pd

params = json.loads(Path(".protocol_params.json").read_text(encoding="utf-8"))
fdr_cut = float(params["fdr_threshold"])
lfc_cut = float(params["log2fc_threshold"])
if not 0 < fdr_cut <= 1 or not np.isfinite(lfc_cut) or lfc_cut < 0:
    raise ValueError("Invalid differential expression thresholds")


def read_result(path, suffix):
    frame = pd.read_csv(path, dtype={"gene": str}, keep_default_na=False)
    if frame.empty or not frame["gene"].is_unique or frame["gene"].str.strip().eq("").any():
        raise ValueError(f"Missing or duplicate genes in {path}")
    for field in ("log2FoldChange", "pvalue", "padj"):
        values = pd.to_numeric(frame[field + suffix])
        if not np.isfinite(values).all() or (field != "log2FoldChange" and not values.between(0, 1).all()):
            raise ValueError(f"Invalid {field} in {path}")
        frame[field + suffix] = values
    return frame


py_df = read_result("results/py_de_results.csv", "")
r_df = read_result("results/r_de_results.csv", "_r")
if set(py_df["gene"]) != set(r_df["gene"]):
    raise ValueError("Python and R results must cover the same genes")
merged = pd.merge(py_df, r_df, on="gene", validate="one_to_one")
py_sig = set(merged.loc[(merged["padj"] < fdr_cut) & (merged["log2FoldChange"].abs() >= lfc_cut), "gene"])
r_sig = set(merged.loc[(merged["padj_r"] < fdr_cut) & (merged["log2FoldChange_r"].abs() >= lfc_cut), "gene"])
union_sig = py_sig | r_sig
inter_sig = py_sig & r_sig
jaccard = round(len(inter_sig) / len(union_sig), 4) if union_sig else None
pearson_r = None
if merged["log2FoldChange"].nunique() > 1 and merged["log2FoldChange_r"].nunique() > 1:
    pearson_r = round(float(merged["log2FoldChange"].corr(merged["log2FoldChange_r"])), 4)
same_direction = merged["log2FoldChange"] * merged["log2FoldChange_r"] > 0
consensus = merged["gene"].isin(inter_sig) & same_direction
conflicts = int((merged["gene"].isin(inter_sig) & ~same_direction).sum())
merged["consensus_significant"] = consensus
merged["pvalue"] = np.maximum(merged["pvalue"], merged["pvalue_r"])
merged["log2FoldChange"] = 0.5 * (merged["log2FoldChange"] + merged["log2FoldChange_r"])
merged["padj"] = np.maximum(merged["padj"], merged["padj_r"])
merged = merged.sort_values("padj").reset_index(drop=True)
merged[["gene", "baseMean", "log2FoldChange", "pvalue", "padj", "consensus_significant"]].to_csv(
    "consensus_de_results.csv", index=False
)

metrics = {
    "jaccard_index": jaccard,
    "log2fc_pearson_r": pearson_r,
    "direction_conflicts_count": conflicts,
    "py_sig_count": len(py_sig),
    "r_sig_count": len(r_sig),
    "consensus_sig_count": int(consensus.sum()),
    "fdr_threshold": fdr_cut,
    "log2fc_threshold": lfc_cut,
}
Path("consensus_metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")

top_hits = merged.loc[merged["consensus_significant"]].head(4)
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

fig, ax = plt.subplots(figsize=(7.2, 5.0), dpi=160)
neg_log_p = -np.log10(np.clip(merged["padj"].values, 1e-50, 1.0))
lfc_vals = merged["log2FoldChange"].values
up_m = merged["consensus_significant"] & (merged["log2FoldChange"] > 0)
dn_m = merged["consensus_significant"] & (merged["log2FoldChange"] < 0)
ns_m = ~(up_m | dn_m)
ax.scatter(lfc_vals[ns_m], neg_log_p[ns_m], s=18, alpha=0.55, color="#8A9490", label="NS")
ax.scatter(lfc_vals[dn_m], neg_log_p[dn_m], s=28, alpha=0.88, color="#2563EB", label=f"Down ({int(dn_m.sum())})")
ax.scatter(lfc_vals[up_m], neg_log_p[up_m], s=28, alpha=0.88, color="#0E5A4D", label=f"Up ({int(up_m.sum())})")
ax.axvline(lfc_cut, ls="--", lw=0.9, color="#6B7280")
ax.axvline(-lfc_cut, ls="--", lw=0.9, color="#6B7280")
ax.axhline(-np.log10(fdr_cut), ls="--", lw=0.9, color="#D97706")
for r in top_hits.itertuples(index=False):
    ax.annotate(
        str(r.gene),
        (float(r.log2FoldChange), -np.log10(max(float(r.padj), 1e-50))),
        fontsize=8,
        xytext=(4, 4),
        textcoords="offset points",
    )
ax.set_xlabel("Difference in mean log2(CPM+1)")
ax.set_ylabel("-log10(maximum BH-adjusted P-value)")
ax.set_title("Python and R logCPM comparison")
ax.legend(frameon=False, fontsize=8)
fig.tight_layout()
fig.savefig("results/consensus_volcano.png")
plt.close(fig)
overlap = jaccard if jaccard is not None else "undefined (no hits)"
correlation = pearson_r if pearson_r is not None else "undefined"
print(f"Concordant hits: {int(consensus.sum())}; Jaccard={overlap}, logCPM effect correlation={correlation}.")
