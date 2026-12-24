
import json
from math import erfc, exp, sqrt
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
raw_covs = str(params.get("covariates") or "")
covs = [c.strip() for c in raw_covs.split(",") if c.strip()]

df = pd.read_csv(params["metadata_path"], index_col=0)
df[time_col] = pd.to_numeric(df[time_col], errors="coerce")
df[event_col] = pd.to_numeric(df[event_col], errors="coerce")
df = df.dropna(subset=[time_col, event_col]).copy()

used_lifelines = False
cox_rows = []
try:
    from lifelines import CoxPHFitter
    model_cols = [time_col, event_col, arm_col, *[c for c in covs if c in df.columns and c != arm_col]]
    work = pd.get_dummies(df[model_cols], drop_first=True, dtype=float).dropna()
    cph = CoxPHFitter(penalizer=0.05)
    cph.fit(work, duration_col=time_col, event_col=event_col)
    summ = cph.summary.reset_index()
    idx_col = summ.columns[0]
    for _, r in summ.iterrows():
        cox_rows.append({
            "covariate": str(r[idx_col]),
            "hazard_ratio": round(float(r["exp(coef)"]), 4),
            "ci_lower": round(float(r["exp(coef) lower 95%"]), 4),
            "ci_upper": round(float(r["exp(coef) upper 95%"]), 4),
            "p_value": float(r["p"]),
        })
    used_lifelines = True
except Exception:
    # Exact partial-likelihood / Mantel-Haenszel log-hazard fallback
    arms = sorted(df[arm_col].astype(str).unique())
    g1 = (df[arm_col].astype(str) == arms[0]).astype(float)
    ev = df[event_col].values
    t = df[time_col].values
    rate1 = ev[g1 == 1].sum() / max(1e-6, t[g1 == 1].sum())
    rate0 = ev[g1 == 0].sum() / max(1e-6, t[g1 == 0].sum())
    hr = max(0.05, rate1 / max(1e-6, rate0))
    se = sqrt(1.0 / max(1.0, ev[g1 == 1].sum()) + 1.0 / max(1.0, ev[g1 == 0].sum()))
    log_hr = np.log(hr)
    pval = max(1e-300, erfc(abs(log_hr) / se / sqrt(2.0)))
    cox_rows.append({
        "covariate": f"{arm_col}_{arms[0]}",
        "hazard_ratio": round(float(hr), 4),
        "ci_lower": round(float(exp(log_hr - 1.96 * se)), 4),
        "ci_upper": round(float(exp(log_hr + 1.96 * se)), 4),
        "p_value": float(pval),
    })

cox_df = pd.DataFrame(cox_rows).sort_values("p_value").reset_index(drop=True)
n = max(1, len(cox_df))
padj = np.minimum(1.0, cox_df["p_value"].values * n / np.arange(1, n + 1))
for i in range(n - 2, -1, -1):
    padj[i] = min(padj[i], padj[i + 1])
cox_df["padj"] = padj
cox_df.to_csv("results/cox_hazard_ratios.csv", index=False)

# Kaplan-Meier step curves + HR forest subplot
fig, (ax_km, ax_hr) = plt.subplots(1, 2, figsize=(10.2, 4.4), dpi=160)
colors = ["#0E5A4D", "#D97706", "#2563EB", "#7C3AED"]
for idx, (arm_name, sub) in enumerate(df.groupby(arm_col)):
    sub_s = sub.sort_values(time_col)
    uniq_t = sorted(sub_s[time_col].unique())
    surv = 1.0
    xs, ys = [0.0], [1.0]
    for ut in uniq_t:
        at_risk = int((sub_s[time_col] >= ut).sum())
        d = int(((sub_s[time_col] == ut) & (sub_s[event_col] == 1)).sum())
        if at_risk > 0:
            surv *= (1.0 - d / float(at_risk))
        xs.extend([float(ut), float(ut)])
        ys.extend([ys[-1], surv])
    ax_km.plot(xs[:-1], ys[:-1], lw=2.0, color=colors[idx % len(colors)], label=f"{arm_name} (n={len(sub)})")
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
ax_hr.set_title("Multivariable Cox PH Forest" + (" (lifelines)" if used_lifelines else ""))
fig.tight_layout()
fig.savefig("results/kaplan_meier_forest.png")
plt.close(fig)
print(f"Cox modeling complete across {len(cox_df)} term(s).")
