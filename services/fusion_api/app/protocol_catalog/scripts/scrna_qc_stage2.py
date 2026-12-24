
import json
from math import erfc, sqrt
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

params = json.loads(Path(".protocol_params.json").read_text(encoding="utf-8"))
cond_col = str(params.get("condition_col") or "condition")
donor_col = str(params.get("donor_col") or "donor_id")

counts = pd.read_csv("results/scrna_filtered_counts.csv", index_col=0)
obs = pd.read_csv("results/scrna_filtered_obs.csv", index_col=0)

lib = np.maximum(counts.sum(axis=0).values, 1.0)
log_norm = np.log1p((counts.values / lib) * 1e4)
centered = log_norm - log_norm.mean(axis=1, keepdims=True)
u, s, vt = np.linalg.svd(centered.T, full_matrices=False)
pc1, pc2 = u[:, 0] * s[0], (u[:, 1] * s[1] if u.shape[1] > 1 else np.zeros(len(obs)))

# Donor-level pseudobulk aggregation to prevent cell-level pseudoreplication
if donor_col in obs.columns and obs[donor_col].nunique() >= 4:
    grp_keys = obs[donor_col].astype(str) + "||" + obs[cond_col].astype(str)
    pb_counts = counts.T.groupby(grp_keys).sum().T
    pb_cond = pd.Series([k.split("||", 1)[1] for k in pb_counts.columns], index=pb_counts.columns)
    pb_lib = np.maximum(pb_counts.sum(axis=0).values, 1.0)
    expr = np.log2((pb_counts.values / pb_lib) * 1e6 + 1.0)
    cond_levels = sorted(pb_cond.unique())
    m_a = (pb_cond == cond_levels[-1]).values
    m_b = (pb_cond == cond_levels[0]).values
else:
    cond_levels = sorted(obs[cond_col].astype(str).unique())
    expr = np.log2((counts.values / lib) * 1e4 + 1.0)
    m_a = (obs[cond_col].astype(str) == cond_levels[-1]).values
    m_b = (obs[cond_col].astype(str) == cond_levels[0]).values

rows = []
for idx, gene in enumerate(counts.index.astype(str)):
    va, vb = expr[idx, m_a], expr[idx, m_b]
    lfc = float(np.mean(va) - np.mean(vb))
    se = float(np.sqrt(np.var(va, ddof=1) / max(1, len(va)) + np.var(vb, ddof=1) / max(1, len(vb)) + 1e-3))
    pval = max(1e-300, erfc(abs(lfc) / se / sqrt(2.0)))
    rows.append({"gene": gene, "log2FoldChange": lfc, "pvalue": pval})

res = pd.DataFrame(rows).sort_values("pvalue").reset_index(drop=True)
n = len(res)
padj = np.minimum(1.0, res["pvalue"].values * n / np.arange(1, n + 1))
for i in range(n - 2, -1, -1):
    padj[i] = min(padj[i], padj[i + 1])
res["padj"] = padj
res.to_csv("results/scrna_pseudobulk_de_results.csv", index=False)

fig, ax = plt.subplots(figsize=(6.8, 4.8), dpi=160)
for lvl, color in zip(sorted(obs[cond_col].astype(str).unique()), ["#0E5A4D", "#D97706", "#2563EB", "#7C3AED"]):
    m = (obs[cond_col].astype(str) == lvl).values
    ax.scatter(pc1[m], pc2[m], s=32, alpha=0.82, label=lvl, color=color)
ax.set_xlabel("PC1")
ax.set_ylabel("PC2")
ax.set_title("scRNA-seq Quality-Filtered Single-Cell Embedding")
ax.legend(frameon=False, fontsize=8)
fig.tight_layout()
fig.savefig("results/scrna_embedding_qc.png")
plt.close(fig)
print(f"Identified {int((res['padj'] < 0.05).sum())} donor-pseudobulk marker genes (FDR < 0.05).")
