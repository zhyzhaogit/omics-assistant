import json
from pathlib import Path
import pandas as pd
from services.chem_mcp import screen_compounds_druglikeness

params = json.loads(Path(".protocol_params.json").read_text(encoding="utf-8"))
max_viol = params["max_lipinski_violations"]
max_mw = params["max_mw"]
min_qed = params["min_qed"]

Path("results").mkdir(exist_ok=True)
path = Path(params["matrix_path"])
in_df = pd.read_csv(path, sep="\t" if path.suffix.lower() == ".tsv" else ",", keep_default_na=False)
target = params["target_gene"].upper()
in_df = in_df.loc[in_df["target_gene"].astype(str).str.strip().str.upper() == target]
if in_df.empty:
    raise ValueError(f"No local compounds labeled for {target}")
records = in_df.to_dict(orient="records")
screened = screen_compounds_druglikeness(
    records,
    max_lipinski_violations=max_viol,
    max_mw=max_mw,
)
for item in screened:
    item["passes_filter"] = bool(item.get("passes_filter") and float(item.get("qed") or 0.0) >= min_qed)

out_df = pd.DataFrame(screened)
if not out_df["valid"].any():
    raise ValueError("No valid SMILES for the selected target")
out_df.to_csv("results/compound_screen_results.csv", index=False)
print(
    f"Screened {len(out_df)} local {target} compounds via RDKit; {int(out_df['passes_filter'].sum())} passed Lipinski, MW, TPSA and QED >= {min_qed}."
)
