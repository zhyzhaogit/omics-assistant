
import json
from pathlib import Path
import pandas as pd
from services.chem_mcp import screen_compounds_druglikeness

params = json.loads(Path(".protocol_params.json").read_text(encoding="utf-8"))
max_viol = int(float(params.get("max_lipinski_violations") or 1))
max_mw = float(params.get("max_mw") or 550.0)
min_qed = float(params.get("min_qed") or 0.35)

Path("results").mkdir(exist_ok=True)
in_df = pd.read_csv(params["matrix_path"])
records = in_df.to_dict(orient="records")
screened = screen_compounds_druglikeness(
    records,
    max_lipinski_violations=max_viol,
    max_mw=max_mw,
)
for item in screened:
    item["passes_filter"] = bool(item.get("passes_filter") and float(item.get("qed") or 0.0) >= min_qed)

out_df = pd.DataFrame(screened)
out_df.to_csv("results/compound_screen_results.csv", index=False)
print(f"Screened {len(out_df)} compounds via RDKit; {int(out_df['passes_filter'].sum())} passed Lipinski + QED >= {min_qed}.")
