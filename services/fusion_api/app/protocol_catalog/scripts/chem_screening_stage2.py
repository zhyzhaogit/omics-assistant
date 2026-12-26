from pathlib import Path
import pandas as pd
from services.chem_mcp import compute_tanimoto_similarity, render_molecule_2d_svg

df = pd.read_csv("results/compound_screen_results.csv")
hits = df.loc[df["passes_filter"]].copy()
if hits.empty:
    print("No compounds passed the filters. No depiction or similarity ranking generated.")
else:
    lead_smiles = str(hits.iloc[0]["canonical_smiles"])
    svg = render_molecule_2d_svg(lead_smiles, width=440, height=300)
    if not svg:
        raise ValueError("Could not render first passing compound")
    Path("results/top_lead_structure_2d.svg").write_text(svg, encoding="utf-8")
    if len(hits) > 1:
        candidates = hits.iloc[1:][["name", "canonical_smiles"]].rename(columns={"canonical_smiles": "smiles"})
        sim = compute_tanimoto_similarity(lead_smiles, candidates.to_dict(orient="records"))
        pd.DataFrame(sim).to_csv("results/tanimoto_similarity_ranking.csv", index=False)
        print(f"Depicted the first hit and ranked {len(sim)} other hits by Morgan Tanimoto similarity.")
    else:
        print("Depicted the only passing compound. Similarity ranking requires two hits.")
