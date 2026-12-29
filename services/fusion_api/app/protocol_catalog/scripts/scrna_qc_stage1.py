import json

import pandas as pd


def validate_scrna_columns(params):
    """Design columns must be independent of metrics written or consumed by QC."""
    qc_columns = {"total_counts", "n_genes_by_counts", "pct_counts_mt", "predicted_doublet"}
    for role in ("donor_col", "condition_col"):
        column = params.get(role)
        if not isinstance(column, str) or not column.strip():
            raise ValueError(f"Invalid string parameter: {role}")
        if column.strip().casefold() in qc_columns:
            raise ValueError(f"{role} cannot use reserved QC column '{column.strip()}'")
    if params["donor_col"].strip().casefold() == params["condition_col"].strip().casefold():
        raise ValueError("Donor and condition columns must differ")


def filter_cells(counts, obs, params):
    """Apply protocol QC with pct_counts_mt in percentage points (0 to 100)."""
    validate_scrna_columns(params)
    if not obs.index.str.strip().is_unique or not counts.index.str.strip().is_unique:
        raise ValueError("Duplicate cell or gene IDs after trimming whitespace")
    for column in obs.columns:
        canonical = column.strip().casefold()
        if canonical in {"pct_counts_mt", "predicted_doublet"} and column != canonical:
            raise ValueError(f"Use the exact QC column name '{canonical}'")
    max_mt = params["max_mt_pct"]
    min_genes = params["min_genes"]
    cond_col = params["condition_col"]
    donor_col = params["donor_col"]
    if donor_col not in obs or obs[donor_col].str.strip().str.lower().isin({"", "na", "nan", "null", "n/a"}).any():
        raise ValueError("Every cell requires a donor ID")
    obs[donor_col] = obs[donor_col].str.strip()
    if obs[cond_col].nunique() != 2:
        raise ValueError("Exactly two conditions are required")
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
    return filtered_counts, filtered_obs


# The executor embeds count_inputs.py before this script. Governance imports the same QC function.
if not globals().get("__package__"):
    params = json.loads(Path(".protocol_params.json").read_text(encoding="utf-8"))
    counts, obs = count_inputs(params)
    filtered_counts, filtered_obs = filter_cells(counts, obs, params)
    Path("results").mkdir(exist_ok=True)
    filtered_obs.to_csv("results/scrna_filtered_obs.csv")
    filtered_counts.to_csv("results/scrna_filtered_counts.csv")
    print(
        f"QC retained {len(filtered_obs)}/{len(obs)} cells across {filtered_obs[params['donor_col']].nunique()} donors."
    )
