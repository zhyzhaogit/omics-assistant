import json
import warnings
from lifelines import CoxPHFitter, KaplanMeierFitter
from lifelines.exceptions import ConvergenceWarning
from scipy.stats import false_discovery_control
from pathlib import Path
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

params = json.loads(Path(".protocol_params.json").read_text(encoding="utf-8"))
time_col = str(params.get("time_col") or "os_months")
event_col = str(params.get("event_col") or "os_event")
arm_col = str(params.get("arm_col") or "treatment_arm")
df = pd.read_csv(".scratch/clinical_model.csv", dtype={arm_col: str})
if df[arm_col].isna().any() or df[arm_col].str.strip().eq("").any() or df[arm_col].nunique() < 2:
    raise ValueError("At least two nonempty arms are required")
work = pd.get_dummies(
    df,
    columns=[arm_col, *[c for c in df.select_dtypes(include="object") if c != arm_col]],
    drop_first=True,
    dtype=float,
)
cph = CoxPHFitter(penalizer=0.05)
with warnings.catch_warnings():
    warnings.simplefilter("error", ConvergenceWarning)
    cph.fit(work, duration_col=time_col, event_col=event_col)
cox_df = cph.summary[["exp(coef)", "exp(coef) lower 95%", "exp(coef) upper 95%", "p"]].copy()
cox_df.columns = ["hazard_ratio", "ci_lower", "ci_upper", "p_value"]
if cox_df.empty or not np.isfinite(cox_df.to_numpy()).all():
    raise ValueError("Cox fit returned invalid estimates")
cox_df = cox_df.rename_axis("covariate").reset_index().sort_values("p_value")
cox_df["padj"] = false_discovery_control(cox_df["p_value"].to_numpy(), method="bh")
cox_df.to_csv("results/cox_hazard_ratios.csv", index=False)

# Kaplan-Meier step curves + HR forest subplot
fig, (ax_km, ax_hr) = plt.subplots(1, 2, figsize=(10.2, 4.4), dpi=160)
colors = ["#0E5A4D", "#D97706", "#2563EB", "#7C3AED"]
for idx, (arm_name, sub) in enumerate(df.groupby(arm_col)):
    km = KaplanMeierFitter().fit(sub[time_col], sub[event_col], label=f"{arm_name} (n={len(sub)})")
    km.plot_survival_function(ax=ax_km, ci_show=False, color=colors[idx % len(colors)])
ax_km.set_ylim(0, 1.05)
ax_km.set_xlabel(f"Follow-up ({time_col})")
ax_km.set_ylabel("Survival Probability")
ax_km.set_title("Kaplan-Meier Survival Curves")
ax_km.legend(frameon=False, fontsize=8)

ypos = np.arange(len(cox_df))
ax_hr.errorbar(
    cox_df["hazard_ratio"],
    ypos,
    xerr=[cox_df["hazard_ratio"] - cox_df["ci_lower"], cox_df["ci_upper"] - cox_df["hazard_ratio"]],
    fmt="o",
    color="#0E5A4D",
    ecolor="#6B7280",
    capsize=3,
)
ax_hr.axvline(1.0, ls="--", lw=1.0, color="#D97706")
ax_hr.set_yticks(ypos)
ax_hr.set_yticklabels(cox_df["covariate"])
ax_hr.set_xlabel("Hazard Ratio (95% CI)")
ax_hr.set_title("Penalized Cox PH (lifelines)")
fig.tight_layout()
fig.savefig("results/kaplan_meier_forest.png")
plt.close(fig)
print(f"Cox modeling complete across {len(cox_df)} term(s).")
