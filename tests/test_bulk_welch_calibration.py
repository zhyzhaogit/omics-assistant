"""Exercise the shipped bulk stage with independent synthetic samples."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy.stats import t

from services.fusion_api.app.protocol_catalog import stage_scripts


@pytest.fixture
def compare(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    params = {
        "condition_col": "condition",
        "test_level": "treated",
        "ref_level": "control",
        "matrix_path": "counts.csv",
        "metadata_path": "metadata.csv",
    }
    Path(".protocol_params.json").write_text(json.dumps(params))
    language, code = stage_scripts("dual_engine_consensus_deg")[0]
    assert language == "python"
    stage = compile(code, "dual_engine_deg_stage1.py", "exec")

    def run(counts, n_ref):
        n = counts.shape[1]
        samples = [f"s{i}" for i in range(n)]
        pd.DataFrame(counts, columns=samples).to_csv("counts.csv")
        groups = ["control"] * n_ref + ["treated"] * (n - n_ref)
        pd.DataFrame({"condition": groups}, index=samples).to_csv("metadata.csv")
        output = Path("results/py_de_results.csv")
        output.unlink(missing_ok=True)
        exec(stage, {})
        return pd.read_csv(output, index_col="gene", float_precision="round_trip").sort_index()

    return run


@pytest.mark.parametrize("n", [2, 3])
def test_global_null_small_groups(compare, n):
    discoveries = 0
    for seed in range(3102026, 3102126):
        counts = np.random.default_rng(seed).poisson(100, size=(200, 2 * n))
        result = compare(counts, n)
        assert len(result) == 200
        assert result.pvalue.between(0, 1).all() and result.padj.between(result.pvalue, 1).all()
        discoveries += int((result.padj < 0.05).any())
    # Under the global null each run with any discovery is a false discovery.
    assert discoveries <= 10, f"{discoveries}/100 global-null runs had discoveries"


def test_welch_effect_sparse_features_and_full_bh(compare, capsys):
    up = np.array([8, 10, 12, 80, 90, 100, 110])
    fixed = np.array([0, 0, 0, 10, 10, 10, 10])
    partial = np.array([0, 0, 0, 1, 2, 3, 4])
    sparse = np.array([0, 0, 1, 0, 1, 0, 0])
    down = 150 - up - fixed - partial - sparse
    counts = np.vstack([up, down, sparse, fixed, partial, np.zeros_like(up)])
    result = compare(counts, 3)
    summary = capsys.readouterr().out
    assert "two-sided Welch t-test (treated vs control)" in summary
    assert "tested 3/6 genes" in summary
    assert (result.loc[3:, ["pvalue", "padj"]] == 1).all().all()
    assert result.loc[0, "log2FoldChange"] > 0 > result.loc[1, "log2FoldChange"]
    assert (result.loc[:1, "padj"] < 0.05).all()
    np.testing.assert_allclose(result.baseMean, counts.mean(axis=1))
    expr = np.log2(counts / 150 * 1e6 + 1)
    control, treated = expr[:, :3], expr[:, 3:]
    effect = treated.mean(axis=1) - control.mean(axis=1)
    np.testing.assert_allclose(result.log2FoldChange, effect, rtol=1e-12)
    a = control[:3].var(axis=1, ddof=1) / 3
    b = treated[:3].var(axis=1, ddof=1) / 4
    df = (a + b) ** 2 / (a**2 / 2 + b**2 / 3)
    p = 2 * t.sf(abs(effect[:3]) / np.sqrt(a + b), df)
    np.testing.assert_allclose(result.pvalue[:3], p, rtol=1e-12)
    ranked = np.sort(p) * 6 / np.arange(1, 4)
    expected = np.minimum.accumulate(np.r_[ranked, 1, 1, 1][::-1])[::-1]
    np.testing.assert_allclose(result.sort_values("pvalue").padj, expected, rtol=1e-12)


def test_roundoff_and_small_resolvable_differences(compare):
    base = 10**15
    for delta in (10, 10**8):
        feature = base + delta * np.array([0, 1, 3, 5])
        result = compare(np.vstack([feature, 2 * base - feature]), 2)
        if delta == 10:
            assert (result[["pvalue", "padj"]] == 1).all().all()
        else:
            assert result.pvalue.between(0, 1, inclusive="neither").all()


@pytest.mark.parametrize("n_ref", [1, 3])
def test_requires_replication_in_each_group(compare, n_ref):
    with pytest.raises(ValueError, match="two independent samples"):
        compare(np.ones((2, 4), dtype=int), n_ref)
    assert not Path("results/py_de_results.csv").exists()
