import json
from pathlib import Path
import numpy as np
import pandas as pd

params = json.loads(Path(".protocol_params.json").read_text(encoding="utf-8"))
time_col = str(params.get("time_col") or "os_months")
event_col = str(params.get("event_col") or "os_event")
arm_col = str(params.get("arm_col") or "treatment_arm")

Path("results").mkdir(exist_ok=True)
path = Path(params["metadata_path"])
df = pd.read_csv(path, sep="\t" if path.suffix.lower() == ".tsv" else ",", index_col=0)
covs = [name.strip() for name in params["covariates"].split(",") if name.strip()]
model = df[[time_col, event_col, arm_col, *covs]].copy()
if model.empty or not model.index.is_unique or model.index.hasnans or model.isna().any().any():
    raise ValueError("Clinical data requires unique patient IDs and complete model columns")
model[time_col] = pd.to_numeric(model[time_col])
model[event_col] = pd.to_numeric(model[event_col])
if not np.isfinite(model[time_col]).all() or (model[time_col] <= 0).any():
    raise ValueError("Follow-up must be finite and positive")
if not model[event_col].isin([0, 1]).all() or not model[event_col].sum():
    raise ValueError("Events must be binary with at least one observed event")
if model[arm_col].nunique() < 2 or model[arm_col].astype(str).str.strip().eq("").any():
    raise ValueError("At least two nonempty arms are required")
if any(model[col].nunique() < 2 for col in covs):
    raise ValueError("Constant covariates cannot be fitted")
df = model
Path(".scratch").mkdir(exist_ok=True)
model.to_csv(".scratch/clinical_model.csv", index=False)

summary = (
    df.groupby(arm_col)
    .agg(
        n_patients=(time_col, "count"),
        events=(event_col, "sum"),
        median_followup=(time_col, "median"),
    )
    .reset_index()
)
summary["censoring_rate"] = 1.0 - (summary["events"] / summary["n_patients"].clip(lower=1))
summary.to_csv("results/cohort_baseline_summary.csv", index=False)
print(f"Cohort verified: {len(df)} patients, {int(df[event_col].sum())} observed events.")
