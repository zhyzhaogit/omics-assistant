import json
from scipy.stats import false_discovery_control, ttest_ind

params = json.loads(Path(".protocol_params.json").read_text(encoding="utf-8"))
cond_col = params["condition_col"]
test_lvl = params["test_level"]
ref_lvl = params["ref_level"]
counts, meta = count_inputs(params)
meta = meta.loc[meta[cond_col].isin([test_lvl, ref_lvl])]
counts = counts.loc[:, meta.index]
if test_lvl == ref_lvl or any((meta[cond_col] == level).sum() < 2 for level in (test_lvl, ref_lvl)):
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

log_cpm = np.log2(counts.values / counts.sum(axis=0).values * 1e6 + 1.0)
test = log_cpm[:, (meta[cond_col] == test_lvl).values]
ref = log_cpm[:, (meta[cond_col] == ref_lvl).values]


def has_variation(group):
    # Ignore roundoff at the scale of the expression values, without a fixed variance floor.
    return np.ptp(group, axis=1) > 10 * np.finfo(float).eps * group.max(axis=1)


testable = has_variation(test) & has_variation(ref)
pvalues = np.ones(len(counts))
if testable.any():
    result = ttest_ind(test[testable], ref[testable], axis=1, equal_var=False, alternative="two-sided")
    if not np.isfinite(result.pvalue).all():
        raise ValueError("Welch test returned non-finite p-values")
    pvalues[testable] = result.pvalue

py_df = pd.DataFrame(
    {
        "gene": counts.index.astype(str),
        "baseMean": counts.mean(axis=1).values,
        "log2FoldChange": test.mean(axis=1) - ref.mean(axis=1),
        "pvalue": pvalues,
        "padj": false_discovery_control(pvalues, method="bh"),
    }
).sort_values("pvalue")
py_df.to_csv("results/py_de_results.csv", index=False)
print(
    f"Python log2(CPM+1), two-sided Welch t-test ({test_lvl} vs {ref_lvl}): "
    f"tested {testable.sum()}/{len(counts)} genes across {len(meta)} independent samples; "
    f"{(~testable).sum()} with no resolvable variation in at least one group retained at p=1 for BH."
)
