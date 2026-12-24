
import json
from pathlib import Path
import numpy as np
import pandas as pd

params = json.loads(Path(".protocol_params.json").read_text(encoding="utf-8"))
cond_col = str(params.get("condition_col") or "condition")
test_lvl = str(params.get("test_level") or "treated")
ref_lvl = str(params.get("ref_level") or "control")

Path("results").mkdir(exist_ok=True)
counts_path = Path(params["matrix_path"])
meta_path = Path(params["metadata_path"])
counts = pd.read_csv(counts_path, index_col=0)
meta = pd.read_csv(meta_path, index_col=0)
if set(counts.index.astype(str)).issubset(set(meta.index.astype(str))) and not set(counts.columns.astype(str)).issubset(set(meta.index.astype(str))):
    counts = counts.T
common = [s for s in counts.columns.astype(str) if s in set(meta.index.astype(str))]
counts = counts[common].apply(pd.to_numeric, errors="coerce").fillna(0)
meta = meta.loc[common]

qc_df = pd.DataFrame({
    "sample_id": common,
    "condition": meta[cond_col].astype(str).values,
    "library_size": counts.sum(axis=0).values,
    "detected_genes": (counts > 0).sum(axis=0).values,
})
qc_df.to_csv("results/sample_qc.csv", index=False)

lib_sizes = np.maximum(counts.sum(axis=0).values, 1.0)
log_cpm = np.log2((counts.values / lib_sizes) * 1e6 + 1.0)
mask_t = (meta[cond_col].astype(str) == test_lvl).values
mask_r = (meta[cond_col].astype(str) == ref_lvl).values

rows = []
from math import erfc, sqrt
for idx, gene in enumerate(counts.index.astype(str)):
    vt = log_cpm[idx, mask_t]
    vr = log_cpm[idx, mask_r]
    lfc = float(np.mean(vt) - np.mean(vr))
    se = float(np.sqrt(np.var(vt, ddof=1) / max(1, len(vt)) + np.var(vr, ddof=1) / max(1, len(vr)) + 1e-4))
    z = abs(lfc) / se
    pval = max(1e-300, erfc(z / sqrt(2.0)))
    rows.append({"gene": gene, "baseMean": float(counts.iloc[idx].mean()), "log2FoldChange": lfc, "pvalue": pval})

py_df = pd.DataFrame(rows).sort_values("pvalue").reset_index(drop=True)
n = len(py_df)
padj = np.minimum(1.0, py_df["pvalue"].values * n / np.arange(1, n + 1))
for i in range(n - 2, -1, -1):
    padj[i] = min(padj[i], padj[i + 1])
py_df["padj"] = padj
py_df.to_csv("results/py_de_results.csv", index=False)
print(f"Python engine evaluated {len(py_df)} genes across {len(common)} samples.")
