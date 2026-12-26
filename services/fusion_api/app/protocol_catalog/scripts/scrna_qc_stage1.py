import json

params = json.loads(Path(".protocol_params.json").read_text(encoding="utf-8"))
max_mt = params["max_mt_pct"]
min_genes = params["min_genes"]
cond_col = params["condition_col"]
donor_col = params["donor_col"]
counts, obs = count_inputs(params)
if donor_col not in obs or obs[donor_col].str.strip().str.lower().isin({"", "na", "nan", "null", "n/a"}).any():
    raise ValueError("Every cell requires a donor ID")
obs[donor_col] = obs[donor_col].str.strip()
if obs[cond_col].nunique() != 2:
    raise ValueError("Exactly two conditions are required")
Path("results").mkdir(exist_ok=True)
obs["n_genes_by_counts"] = (counts > 0).sum(axis=0).values
obs["total_counts"] = counts.sum(axis=0).values
if "pct_counts_mt" not in obs.columns:
    mt_mask = counts.index.astype(str).str.upper().str.startswith(("MT-", "MT_"))
    if not mt_mask.any():
        raise ValueError("Provide pct_counts_mt or genes with mitochondrial prefixes")
    obs["pct_counts_mt"] = (counts.loc[mt_mask].sum(axis=0) / counts.sum(axis=0).clip(lower=1) * 100.0).values

mt = pd.to_numeric(obs["pct_counts_mt"])
if not mt.between(0, 100).all():
    raise ValueError("Invalid mitochondrial percentages")
keep = (mt <= max_mt) & (obs["n_genes_by_counts"] >= min_genes)
if "predicted_doublet" in obs:
    flags = obs["predicted_doublet"].str.strip().str.lower()
    if not flags.isin({"true", "1", "yes", "false", "0", "no"}).all():
        raise ValueError("Invalid doublet flags")
    keep &= ~flags.isin({"true", "1", "yes"})
filtered_obs = obs.loc[keep].copy()
filtered_counts = counts.loc[:, keep]
replication = filtered_obs.groupby(cond_col)[donor_col].nunique()
if len(replication) != 2 or replication.min() < 2 or filtered_obs.groupby(donor_col)[cond_col].nunique().max() != 1:
    raise ValueError("Each condition requires at least two independent donors after QC")

filtered_obs.to_csv("results/scrna_filtered_obs.csv")
filtered_counts.to_csv("results/scrna_filtered_counts.csv")
print(f"QC retained {len(filtered_obs)}/{len(obs)} cells across {filtered_obs[donor_col].nunique()} donors.")
