import json
from math import erfc, sqrt
from pathlib import Path
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

params = json.loads(Path(".protocol_params.json").read_text(encoding="utf-8"))
cond_col = params["condition_col"]
donor_col = params["donor_col"]

counts = pd.read_csv("results/scrna_filtered_counts.csv", dtype=str, keep_default_na=False)
counts = counts.set_index(counts.columns[0]).apply(pd.to_numeric)
obs = pd.read_csv("results/scrna_filtered_obs.csv", dtype=str, keep_default_na=False)
obs = obs.set_index(obs.columns[0])

lib = np.maximum(counts.sum(axis=0).values, 1.0)
log_norm = np.log1p((counts.values / lib) * 1e4)
centered = log_norm - log_norm.mean(axis=1, keepdims=True)
u, s, vt = np.linalg.svd(centered.T, full_matrices=False)
pc1, pc2 = u[:, 0] * s[0], (u[:, 1] * s[1] if u.shape[1] > 1 else np.zeros(len(obs)))

if not counts.columns.equals(obs.index):
    raise ValueError("Filtered cells and metadata are misaligned")
donors = obs[[donor_col, cond_col]].drop_duplicates()
replication = donors.groupby(cond_col).size()
if donors.eq("").any().any() or donors[donor_col].duplicated().any() or len(replication) != 2 or replication.min() < 2:
    raise ValueError("Two independent donor groups with replication are required")
pb_counts = counts.T.groupby(obs[donor_col]).sum().T
pb_cond = donors.set_index(donor_col).loc[pb_counts.columns, cond_col]
expr = np.log2(pb_counts.values / pb_counts.sum(axis=0).values * 1e6 + 1.0)
cond_levels = sorted(pb_cond.unique())
m_a = (pb_cond == cond_levels[1]).values
m_b = (pb_cond == cond_levels[0]).values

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
print(
    f"Donor pseudobulk logCPM ({cond_levels[1]} vs {cond_levels[0]}): {int((res['padj'] < 0.05).sum())} genes with BH-adjusted p < 0.05."
)
