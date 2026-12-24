
import json
from pathlib import Path
import pandas as pd

params = json.loads(Path(".protocol_params.json").read_text(encoding="utf-8"))
time_col = str(params.get("time_col") or "os_months")
event_col = str(params.get("event_col") or "os_event")
arm_col = str(params.get("arm_col") or "treatment_arm")

Path("results").mkdir(exist_ok=True)
df = pd.read_csv(params["metadata_path"], index_col=0)
df[time_col] = pd.to_numeric(df[time_col], errors="coerce")
df[event_col] = pd.to_numeric(df[event_col], errors="coerce")
df = df.dropna(subset=[time_col, event_col])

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
