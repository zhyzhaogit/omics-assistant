import csv
import json
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd


def read_clinical_model(path, time_col, event_col, arm_col, covariates):
    """Use the same patient identities, arm labels and endpoints for validation and fitting."""
    sep = "\t" if path.suffix.lower() == ".tsv" else ","
    with path.open(encoding="utf-8-sig", newline="") as stream:
        header = next((row for row in csv.reader(stream, delimiter=sep) if any(field.strip() for field in row)), [])
    columns = [time_col, event_col, arm_col, *covariates]
    if not header or len(set(header)) != len(header) or len(set(columns)) != len(columns):
        raise ValueError("Clinical data requires distinct column identifiers")
    table = pd.read_csv(path, sep=sep, dtype={0: str, event_col: str, arm_col: str})
    if not isinstance(table.index, pd.RangeIndex):
        raise ValueError("Clinical data rows must match the table header")
    model = table.set_index(table.columns[0])[columns].copy()
    if model.empty or not model.index.is_unique or model.index.hasnans or model.isna().any().any():
        raise ValueError("Clinical data requires unique patient IDs and complete model columns")
    if (model.index.str.strip() == "").any():
        raise ValueError("Empty patient identifier")
    model[time_col] = pd.to_numeric(model[time_col])
    model[event_col] = pd.to_numeric(model[event_col])
    if not np.isfinite(model[time_col]).all() or (model[time_col] <= 0).any():
        raise ValueError("Follow-up must be finite and positive")
    if not model[event_col].sum() or any(Decimal(token) not in (0, 1) for token in table[event_col]):
        raise ValueError("Events must be binary with at least one observed event")
    if model[arm_col].nunique() < 2 or model[arm_col].str.strip().eq("").any():
        raise ValueError("At least two nonempty arms are required")
    if any(model[col].nunique() < 2 for col in covariates):
        raise ValueError("Constant covariates cannot be fitted")
    return model


if not globals().get("__package__"):
    params = json.loads(Path(".protocol_params.json").read_text(encoding="utf-8"))
    time_col = str(params.get("time_col") or "os_months")
    event_col = str(params.get("event_col") or "os_event")
    arm_col = str(params.get("arm_col") or "treatment_arm")
    covariates = [name.strip() for name in params["covariates"].split(",") if name.strip()]
    model = read_clinical_model(Path(params["metadata_path"]), time_col, event_col, arm_col, covariates)
    Path(".scratch").mkdir(exist_ok=True)
    model.to_csv(".scratch/clinical_model.csv", index=False)

    summary = (
        model.groupby(arm_col)
        .agg(
            n_patients=(time_col, "count"),
            events=(event_col, "sum"),
            median_followup=(time_col, "median"),
        )
        .reset_index()
    )
    summary["censoring_rate"] = 1.0 - (summary["events"] / summary["n_patients"])
    Path("results").mkdir(exist_ok=True)
    summary.to_csv("results/cohort_baseline_summary.csv", index=False)
    print(f"Cohort verified: {len(model)} patients, {int(model[event_col].sum())} observed events.")
