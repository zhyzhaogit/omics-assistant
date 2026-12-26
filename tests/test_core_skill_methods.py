"""Independent offline checks for the seven worked examples and their limits."""

import json
import re
from itertools import combinations, permutations
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from lifelines import KaplanMeierFitter
from pydeseq2.dds import DeseqDataSet
from pydeseq2.ds import DeseqStats
from scipy.cluster.hierarchy import cut_tree, linkage
from scipy.stats import false_discovery_control, hypergeom
from statsmodels.stats.meta_analysis import combine_effects

from services.skill_catalog import DEFAULT_SKILL_DIR


def guide(skill_id):
    (path,) = DEFAULT_SKILL_DIR.glob(f"*/{skill_id}/SKILL.md")
    return path.read_text(encoding="utf-8").split("---\n", 2)[2]


def test_core_query_examples():
    queries = json.loads((Path(__file__).parent / "fixtures/skill-queries-core.json").read_text(encoding="utf-8"))
    assert len(queries) == 7
    for skill_id, examples in queries.items():
        assert "复算例" in guide(skill_id)
        assert len(examples) == len(set(examples)) == 4
        for index, question in enumerate(examples):
            assert question.strip() and skill_id not in question.lower()
            assert bool(re.search("[一-鿿]", question)) == (index < 2)


def test_average_linkage_membership_ignores_order_and_constant_feature():
    body = guide("bulk-omics-clustering")
    profiles = pd.DataFrame([[0, 0], [1, 0], [8, 9], [8, 11]], index=list("ABCD"))
    profiles["constant"] = 7
    varying = profiles.loc[:, profiles.nunique() > 1]
    assert varying.shape == (4, 2)
    for order in permutations(profiles.index):
        tree = linkage(varying.loc[list(order)], method="average", metric="euclidean")
        clusters = dict(zip(order, cut_tree(tree, n_clusters=2).ravel(), strict=True))
        pairs = [(a, b) for a, b in combinations(profiles.index, 2) if clusters[a] == clusters[b]]
        assert pairs == [("A", "B"), ("C", "D")]
        assert "、".join(f"{a}–{b}" for a, b in pairs) in body
    assert "重复 ID 或非有限值" in body and "暂停计算" in body


def test_paired_counts_contrast_and_bh_denominator():
    body = guide("bulk-rnaseq-counts-to-de-deseq2")
    assert "FPKM" in body and "取整结果均停止计数拟合" in body
    adjusted = false_discovery_control([0.18, 0.015, 0.09, 0.12])
    assert "、".join(f"{value:.2f}" for value in adjusted) in body

    samples = [f"s{i}" for i in range(10)]
    metadata = pd.DataFrame({"subject": list("aabbccddee"), "group": ["ref", "target"] * 5}, index=samples)
    counts = pd.DataFrame(np.random.default_rng(42).negative_binomial(10, 0.2, (10, 60)), index=samples)
    counts.columns = counts.columns.astype(str)
    counts["signal"] = [20, 200, 23, 230, 17, 170, 19, 190, 21, 210]
    counts["empty"] = 0
    aligned = metadata.iloc[::-1].loc[counts.index]
    assert pd.crosstab(aligned.subject, aligned.group).eq(1).all().all()
    dds = DeseqDataSet(
        counts=counts, metadata=aligned, design="~ subject + group", fit_type="mean", n_cpus=1, quiet=True
    )
    dds.deseq2()

    def compare(target, reference):
        stats = DeseqStats(dds, contrast=["group", target, reference], independent_filter=False, n_cpus=1, quiet=True)
        stats.summary()
        return stats.results_df

    forward = compare("target", "ref")
    reverse = compare("ref", "target")
    assert forward.loc["signal", "log2FoldChange"] > 2
    assert forward.loc["empty", ["pvalue", "padj"]].isna().all()
    valid = forward.dropna(subset=["pvalue"])
    assert len(valid) == 61
    np.testing.assert_allclose(valid.padj, false_discovery_control(valid.pvalue))
    np.testing.assert_allclose(forward.log2FoldChange, -reverse.log2FoldChange)
    np.testing.assert_allclose(forward.pvalue, reverse.pvalue)


def test_enrichment_exact_tail_includes_zero_overlap_and_deduplicates_members():
    body = guide("functional-enrichment-from-degs")
    universe = set("ABCDEF")
    candidates = set("AB")
    draws = list(combinations(universe, 2))
    tails = []
    for members in ["AAB", "AC", "EF"]:
        term = set(members)
        observed = len(candidates & term)
        tail = sum(len(term.intersection(pair)) >= observed for pair in draws) / len(draws)
        assert tail == pytest.approx(hypergeom.sf(observed - 1, len(universe), len(term), len(candidates)))
        tails.append(tail)
    assert tails == pytest.approx([1 / 15, 9 / 15, 1])
    assert "、".join(f"{p:g}" for p in false_discovery_control(tails)) in body
    assert "混用背景时停止" in body and "集合内去重" in body


def test_qc_does_not_count_cells_as_donors():
    body = guide("scrnaseq-scanpy-core-analysis")
    cells = pd.DataFrame(
        {"group": list("AAABB"), "donor": list("aabcd"), "doublet": [False, False, True, False, False]}
    )
    kept = cells.loc[~cells.doublet]
    assert f"细胞 {len(cells)}→{len(kept)}，供体 {cells.donor.nunique()}→{kept.donor.nunique()}" in body
    assert kept.groupby("group").size().to_dict() == {"A": 2, "B": 2}
    assert kept.groupby("group").donor.nunique().to_dict() == {"A": 1, "B": 2}
    assert "少于两名有效供体时停止组间推断" in body and "缺少供体 ID 时只报告细胞描述" in body


def test_meta_analysis_independent_studies_and_small_study_limit():
    body = guide("evidence-synthesis-meta-analysis")
    rows = pd.DataFrame({"cohort": list("ABCC"), "effect": [0.0, 2.0, 4.0, 4.0], "se": [1.0, 1.0, 1.0, 1.0]})
    unique = rows.drop_duplicates()
    assert unique.cohort.is_unique and len(unique) == 3
    result = combine_effects(unique.effect, unique.se**2, method_re="dl")
    assert (result.q, result.tau2, result.i2, result.mean_effect_re) == pytest.approx((8, 3, 0.75, 2))
    assert "Q=8，τ²=3，I²=75%，合并值 2" in body
    lower, upper = result.conf_int()[1]
    assert [lower, upper] == pytest.approx([-0.2632, 4.2632], abs=0.0001)
    assert "[−0.2632, 4.2632]" in body
    assert "重复队列" in body and "不可比效应分列" in body
    assert "k < 10" in body and "跳过 Egger" in body


@pytest.mark.parametrize(
    ("events", "survival", "median"),
    [
        ([1, 0, 1], [2 / 3, 0], 5),
        ([1, 0, 0], [2 / 3, 2 / 3], None),
        ([0, 0, 0], [1, 1], None),
        ([1, 1, 0], [1 / 3, 1 / 3], 2),
    ],
)
def test_km_ties_and_unreached_median(events, survival, median):
    body = guide("survival-analysis-clinical")
    model = KaplanMeierFitter().fit([2, 2, 5], events)
    table = model.event_table.loc[[2, 5]]
    assert table.at_risk.tolist() == [3, 1]
    assert table.observed.tolist() == [sum(events[:2]), events[2]]
    assert table.censored.tolist() == [2 - sum(events[:2]), 1 - events[2]]
    assert model.predict([2, 5]).tolist() == pytest.approx(survival)
    assert model.median_survival_time_ == (np.inf if median is None else median)
    assert "风险集为 3、1，生存率为 2/3、0，中位数为 5 月" in body
    assert "数值留空" in body and "编码不明" in body


def test_paired_design_detects_lost_pairs_and_aliased_batch():
    body = guide("experimental-design-statistics")
    scores = pd.DataFrame({"subject": list("aabb"), "group": [0, 1, 0, 1], "value": [4, 7, 8, 9]})
    pairs = scores.pivot(index="subject", columns="group", values="value")
    assert (pairs[1] - pairs[0]).tolist() == [3, 1]
    design = np.column_stack([np.ones(4), scores.subject == "b", scores.group])
    rank = np.linalg.matrix_rank(design)
    assert f"n=4，r={rank}，残差自由度={4 - rank}" in body
    confounded = np.column_stack([design, scores.group])
    assert np.linalg.matrix_rank(confounded) == rank < confounded.shape[1]
    assert "无法单独估计组效应" in body
    incomplete = scores.iloc[:-1].pivot(index="subject", columns="group", values="value")
    assert len(incomplete.dropna()) == 1
    assert "完整对不足两对" in body and "仅给描述统计" in body
