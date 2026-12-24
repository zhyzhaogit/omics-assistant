
import json
from pathlib import Path
import pandas as pd
from services.chem_mcp import compute_tanimoto_similarity, render_molecule_2d_svg

df = pd.read_csv("results/compound_screen_results.csv")
valid_df = df.loc[df["valid"] == True].copy()
if len(valid_df) >= 2:
    lead_smiles = str(valid_df.iloc[0]["canonical_smiles"])
    candidates = {str(r["name"]): str(r["canonical_smiles"]) for _, r in valid_df.iterrows()}
    sim = compute_tanimoto_similarity(lead_smiles, candidates)
    pd.DataFrame(sim).to_csv("results/tanimoto_similarity_ranking.csv", index=False)
    svg = render_molecule_2d_svg(lead_smiles, width=440, height=300)
    if svg:
        Path("results/top_lead_structure_2d.svg").write_text(svg, encoding="utf-8")
print(f"Generated Morgan Tanimoto similarity ranking and top lead 2D depiction.")
