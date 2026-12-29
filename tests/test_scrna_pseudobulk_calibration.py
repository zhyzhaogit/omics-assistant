"""Exercise the shipped single-cell comparison on filtered cell-level counts."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from matplotlib.figure import Figure
from scipy.stats import t

from services.fusion_api.app.protocol_catalog import stage_scripts


@pytest.fixture
def compare(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    params = {"condition_col": "condition", "donor_col": "donor_id"}
    Path(".protocol_params.json").write_text(json.dumps(params))
    results = Path("results")
    results.mkdir()
    cells = [f"cell{i}" for i in range(80)]
    obs = pd.DataFrame(
        {"donor_id": np.repeat(np.arange(8), 10), "condition": np.repeat(["control", "treated"], 40)},
        index=cells,
    )
    obs.to_csv(results / "scrna_filtered_obs.csv")
    language, source = stage_scripts("scanpy_scrna_qc_annotation")[1]
    assert language == "python"
    stage = compile(source, "scrna_qc_stage2.py", "exec")

    def run(counts):
        pd.DataFrame(counts, columns=cells).to_csv(results / "scrna_filtered_counts.csv")
        output = results / "scrna_pseudobulk_de_results.csv"
        output.unlink(missing_ok=True)
        exec(stage, {})
        return pd.read_csv(output, index_col="gene").sort_index()

    return run


def test_global_null_with_shared_donor_rates(compare, monkeypatch):
    # Skip only plot layout and PNG rendering across the 100 replicates.
    monkeypatch.setattr(Figure, "tight_layout", lambda self: None)
    monkeypatch.setattr(Figure, "savefig", lambda self, path: None)
    discoveries = 0
    for n in range(100):
        rng = np.random.default_rng(3102026 + n)
        rates = 5 * rng.gamma(5, 0.2, size=(200, 8))
        result = compare(rng.poisson(np.repeat(rates, 10, axis=1)))
        assert len(result) == 200
        assert result.pvalue.between(0, 1).all() and result.padj.between(0, 1).all()
        discoveries += int((result.padj < 0.05).any())
    # Under the global null, FDR is the probability of at least one rejection.
    assert discoveries <= 10, f"{discoveries}/100 global-null runs had discoveries"


def test_welch_contrast_and_constant_features(compare, capsys):
    # Equal library sizes, two opposing signals and three degenerate features.
    up = np.array([9, 10, 11, 10, 80, 90, 100, 110])
    fixed = np.array([0, 0, 0, 0, 10, 10, 10, 10])
    partial = np.array([0, 0, 0, 0, 1, 2, 3, 4])
    counts = np.vstack([up, 150 - up - fixed - partial, fixed, partial, np.zeros(8, dtype=int)])
    result = compare(np.repeat(counts, 10, axis=1))
    summary = capsys.readouterr().out
    assert "two-sided Welch t-test (treated vs control)" in summary
    assert "tested 2/5 genes" in summary
    assert "3 with zero within-group variation in at least one group retained at p=1 for BH" in summary
    assert result.loc[0, "log2FoldChange"] > 0 > result.loc[1, "log2FoldChange"]
    assert (result.loc[[0, 1], "padj"] < 0.05).all()
    assert (result.loc[[2, 3, 4], ["pvalue", "padj"]] == 1).all().all()

    control, treated = np.split(np.log2(up / 150 * 1e6 + 1), 2)
    effect = treated.mean() - control.mean()
    a, b = treated.var(ddof=1) / 4, control.var(ddof=1) / 4
    df = (a + b) ** 2 / (a**2 / 3 + b**2 / 3)
    assert result.loc[0, "log2FoldChange"] == pytest.approx(effect)
    assert result.loc[0, "pvalue"] == pytest.approx(2 * t.sf(effect / np.sqrt(a + b), df))
    p1, p2 = sorted(result.loc[[0, 1], "pvalue"])
    np.testing.assert_allclose(sorted(result.padj)[:2], [min(5 * p1, 5 * p2 / 2), 5 * p2 / 2])


def test_no_testable_genes_reported_explicitly(compare, capsys):
    result = compare(np.ones((1, 80), dtype=int))
    assert "tested 0/1 genes" in capsys.readouterr().out
    assert result.loc[0, "pvalue"] == result.loc[0, "padj"] == 1


@pytest.mark.parametrize("value", [0, 2**60, 2**61])
def test_empty_or_overflowed_donor_library_stops_comparison(compare, value):
    counts = np.ones((2, 80), dtype=np.int64)
    counts[:, :10] = value
    with pytest.raises(ValueError, match="Invalid donor pseudobulk"):
        compare(counts)
    assert not Path("results/scrna_pseudobulk_de_results.csv").exists()
