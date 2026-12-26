import json
from math import erfc, sqrt

params = json.loads(Path(".protocol_params.json").read_text(encoding="utf-8"))
cond_col = params["condition_col"]
test_lvl = params["test_level"]
ref_lvl = params["ref_level"]
counts, meta = count_inputs(params)
meta = meta.loc[meta[cond_col].isin([test_lvl, ref_lvl])]
counts = counts.loc[:, meta.index]
if any((meta[cond_col] == level).sum() < 2 for level in (test_lvl, ref_lvl)):
    raise ValueError("At least two independent samples per group are required")
if "donor_id" in meta:
    donors = meta["donor_id"].str.strip()
    if donors.str.lower().isin({"", "na", "nan", "null", "n/a"}).any() or donors.duplicated().any():
        raise ValueError("Independent samples require distinct nonempty donor IDs")
if (counts.sum(axis=0) <= 0).any():
    raise ValueError("Empty count library")

Path("results").mkdir(exist_ok=True)
# Hand off the exact aligned raw counts and contrast to base R without a JSON dependency.
Path(".scratch").mkdir(exist_ok=True)
counts.to_csv(".scratch/contrast_counts.csv")
(meta[cond_col] == test_lvl).astype(int).to_csv(".scratch/test_group.csv", index=False, header=False)
qc_df = pd.DataFrame(
    {
        "sample_id": meta.index,
        "condition": meta[cond_col].astype(str).values,
        "library_size": counts.sum(axis=0).values,
        "detected_genes": (counts > 0).sum(axis=0).values,
    }
)
qc_df.to_csv("results/sample_qc.csv", index=False)

lib_sizes = np.maximum(counts.sum(axis=0).values, 1.0)
log_cpm = np.log2((counts.values / lib_sizes) * 1e6 + 1.0)
mask_t = (meta[cond_col].astype(str) == test_lvl).values
mask_r = (meta[cond_col].astype(str) == ref_lvl).values

rows = []
for idx, gene in enumerate(counts.index.astype(str)):
    vt = log_cpm[idx, mask_t]
    vr = log_cpm[idx, mask_r]
    lfc = float(np.mean(vt) - np.mean(vr))
    se = float(np.sqrt(np.var(vt, ddof=1) / max(1, len(vt)) + np.var(vr, ddof=1) / max(1, len(vr)) + 1e-4))
    z = abs(lfc) / se
    pval = max(1e-300, erfc(z / sqrt(2.0)))
    rows.append({"gene": gene, "baseMean": float(counts.iloc[idx].mean()), "log2FoldChange": lfc, "pvalue": pval})

py_df = pd.DataFrame(rows).sort_values("pvalue").reset_index(drop=True)
n = len(py_df)
padj = np.minimum(1.0, py_df["pvalue"].values * n / np.arange(1, n + 1))
for i in range(n - 2, -1, -1):
    padj[i] = min(padj[i], padj[i + 1])
py_df["padj"] = padj
py_df.to_csv("results/py_de_results.csv", index=False)
print(f"Python logCPM normal approximation: {len(py_df)} genes, {len(meta)} samples ({test_lvl} vs {ref_lvl}).")
