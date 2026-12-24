
import json
from pathlib import Path
import pandas as pd

params = json.loads(Path(".protocol_params.json").read_text(encoding="utf-8"))
max_mt = float(params.get("max_mt_pct") or 20.0)
min_genes = int(float(params.get("min_genes") or 5))
cond_col = str(params.get("condition_col") or "condition")
donor_col = str(params.get("donor_col") or "donor_id")

Path("results").mkdir(exist_ok=True)
counts = pd.read_csv(params["matrix_path"], index_col=0)
obs = pd.read_csv(params["metadata_path"], index_col=0)
if set(counts.index.astype(str)).issubset(set(obs.index.astype(str))) and not set(counts.columns.astype(str)).issubset(set(obs.index.astype(str))):
    counts = counts.T
common = [c for c in counts.columns.astype(str) if c in set(obs.index.astype(str))]
counts = counts[common].apply(pd.to_numeric, errors="coerce").fillna(0)
obs = obs.loc[common].copy()

obs["n_genes_by_counts"] = (counts > 0).sum(axis=0).values
obs["total_counts"] = counts.sum(axis=0).values
if "pct_counts_mt" not in obs.columns:
    mt_mask = counts.index.astype(str).str.upper().str.startswith(("MT-", "MT_"))
    obs["pct_counts_mt"] = (counts.loc[mt_mask].sum(axis=0) / counts.sum(axis=0).clip(lower=1) * 100.0).values

dbl_mask = obs["predicted_doublet"].astype(str).str.lower().isin({"true", "1", "yes"}) if "predicted_doublet" in obs.columns else pd.Series(False, index=obs.index)
keep = (pd.to_numeric(obs["pct_counts_mt"], errors="coerce").fillna(0) <= max_mt) & (obs["n_genes_by_counts"] >= min_genes) & (~dbl_mask)
filtered_obs = obs.loc[keep].copy()
filtered_counts = counts.loc[:, keep]

filtered_obs.to_csv("results/scrna_filtered_obs.csv")
filtered_counts.to_csv("results/scrna_filtered_counts.csv")
print(f"scRNA QC retained {len(filtered_obs)}/{len(obs)} high-quality singlets across {filtered_obs[donor_col].nunique() if donor_col in filtered_obs.columns else 'N/A'} donors.")
