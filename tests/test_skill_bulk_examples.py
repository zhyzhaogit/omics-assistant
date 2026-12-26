"""Recompute the published bulk guide examples from their stated inputs."""

import re
from fractions import Fraction
from itertools import combinations

import numpy as np
import pandas as pd
import pytest
from scipy.spatial.distance import braycurtis
from scipy.stats import entropy, false_discovery_control, pearsonr, sem

from services.skill_catalog import DEFAULT_SKILL_DIR


def examples(skill_id):
    path = DEFAULT_SKILL_DIR / "genomics" / skill_id / "SKILL.md"
    lines = path.read_text(encoding="utf-8").replace("−", "-").splitlines()
    (positive,) = (line for line in lines if line.startswith("正例："))
    (negative,) = (line for line in lines if line.startswith("反例："))
    return positive, negative


def vectors(line):
    """Read the parenthesized numeric lists, including exact tail fractions."""
    return [
        np.array([np.nan if item == "缺失" else float(Fraction(item)) for item in group.split(",")])
        for group in re.findall(r"\(([^()]+)\)", line)
    ]


def test_cancer_cohort_counts_patients_once():
    case, limit = examples("cancer-cohort-genomics")
    assert "甲两份均阳性" in case and "乙一份阴性" in case and "丙无记录" in case
    roster = set(re.search(r"名册(\w+)，", case)[1])
    outcomes = pd.Series([True, True, False], index=["甲", "甲", "乙"]).groupby(level=0).any()
    assert f"覆盖 {len(outcomes)}/{len(roster)}" in case
    assert f"阳性 {outcomes.sum()}/{len(outcomes)}" in case
    assert f"未知 {len(roster.difference(outcomes.index))} 人" in case
    assert "只保留甲" in limit and "拒绝给出" in limit


def test_coexpression_leave_one_out_and_membership():
    case, limit = examples("coexpression-network")
    x, y = vectors(case)
    assert "r=-1" in case
    for i in range(len(x)):
        assert pearsonr(np.delete(x, i), np.delete(y, i)).statistic == pytest.approx(-1)
    original, revised = map(set, re.search(r"原模块 (\w+) 与重算 (\w+)", case).groups())
    assert f"Jaccard 为 {len(original & revised)}/{len(original | revised)}" in case
    x, y = vectors(limit)
    assert pearsonr(x, y).statistic > 0 and "全量相关为正" in limit
    assert pearsonr(x[:-1], y[:-1]).statistic == pytest.approx(-1)
    assert "留出末行后 r=-1" in limit


def test_consensus_agreement_with_heterogeneity():
    case, limit = examples("consensus-disease-signature")
    estimates = np.fromstring(case.split("估计为 ")[1].split("，")[0].replace("、", ","), sep=",")
    se = float(re.search(r"标准误均为 ([\d.]+)", case)[1])
    center = estimates.mean()  # Equal precision in this example.
    q = np.sum(((estimates - center) / se) ** 2)
    assert f"方向支持 {(estimates > 0).sum()}/{len(estimates)}" in case
    assert f"加权中心 {center:g}" in case and f"Q={q:g}，" in case
    assert f"I²={1 - (len(estimates) - 1) / q:.0%}" in case
    assert "第一队列的重复分析" in limit and f"独立数为 {len(estimates) - 1}" in limit


def test_concordance_after_reference_reversal():
    case, limit = examples("direction-of-effect-concordance")
    assert "甲表为目标减参照" in case and "乙表为参照减目标" in case
    left, right = vectors(case)
    signs = list(zip(np.sign(left), np.sign(-right), strict=True))
    counts = [signs.count(pair) for pair in [(1, 1), (1, -1), (-1, 1), (-1, -1)]]
    assert "++、+-、-+、-- 依次为 " + "、".join(map(str, counts)) in case
    assert f"一致率 {counts[0] + counts[3]}/{sum(counts)}" in case
    assert "未注明比较顺序" in limit and "停止" in limit


def test_external_panel_errors_and_leakage():
    case, limit = examples("elastic-net-biomarker-panel")
    measured, predicted = vectors(case)
    errors = predicted - measured
    assert f"偏差 {errors.mean():g}" in case
    assert f"MAE={abs(errors).mean():g}" in case
    assert f"RMSE≈{np.sqrt(np.mean(errors**2)):.4f}" in case
    assert "同一人" in limit and "1 人重叠" in limit and "不能证明" in limit


def test_lipid_subtotal_and_bh():
    case, limit = examples("lipidomics-summary-stats")
    micro, nano = map(float, re.search(r"([\d.]+) µmol/L 和 ([\d.]+) nmol/L", case).groups())
    total = micro + nano / 1000
    assert f"类别小计 {total:g} µmol/L" in case
    assert f"{2 * total:g} µmol/L" in limit and "重复计数" in limit
    raw, adjusted = vectors(case)
    np.testing.assert_allclose(false_discovery_control(raw), adjusted)


def test_community_distances_depend_on_scale():
    case, limit = examples("microbiome-analysis")
    left, right = vectors(case)
    assert f"总量分别为 {left.sum():g} 和 {right.sum():g}" in case
    for counts in [left, right]:
        assert f"ln 2≈{entropy(counts):.4f}" in case
    assert f"比例距离为 {braycurtis(left / left.sum(), right / right.sum()):g}" in case
    assert f"原计数距离为 {abs(left - right).sum():g}/{(left + right).sum():g}" in case
    first, second, unknown = map(int, re.findall(r"(\d+)%", limit))
    assert 100 - first - second == unknown > 0 and "不能报告" in limit


def test_multi_omics_join_by_key():
    case, limit = examples("multi-omics-integration")
    first, second, third = re.search(r"三表依次为 ([A-Z、]+)", case)[1].split("、")
    shared = set(first) & set(second) & set(third)
    assert "并集 " + "".join(sorted(set(first + second + third))) in case
    (key,) = shared
    (values,) = vectors(case)
    lookup = dict(zip(second, values, strict=True))
    assert f"全交集仅 {key}" in case and f"{key} 对应 {lookup[key]:g}" in case
    duplicate = re.search(r"第二表改成 ([A-Z]+)", limit)[1]
    assert duplicate.count(key) == 2 and "暂停合并" in limit


def test_protein_effect_with_missing_values():
    case, limit = examples("proteomics-diff-exp")
    target, reference, raw, adjusted = vectors(case)
    assert f"有效数 {np.isfinite(target).sum()} 和 {np.isfinite(reference).sum()}" in case
    difference = np.nanmean(target) - np.nanmean(reference)
    assert f"差值 {difference:+g}" in case and f"几何均值比 {2**difference:g}" in case
    np.testing.assert_allclose(false_discovery_control(raw), adjusted)
    assert "参照组三项均缺失" in limit and "效应与检验留空" in limit


def test_serum_change_uses_paired_visits():
    case, limit = examples("serum-proteomics-treatment-response")
    visits = re.findall(r"(\d+)→(\d+|缺失)", case)
    baseline = np.array([float(start) for start, _ in visits])
    followup = np.array([float(end) if end != "缺失" else np.nan for _, end in visits])
    changes = (followup - baseline)[np.isfinite(followup)]
    assert f"完整 {len(changes)} 对" in case and f"失访 {len(visits) - len(changes)} 人" in case
    assert f"平均变化 {changes.mean():+g}" in case and f"标准误 {sem(changes):g}" in case
    unpaired = np.nanmean(followup) - baseline.mean()
    assert unpaired != changes.mean() and f"得 {unpaired:g}" in limit


def test_response_tails_by_enumeration():
    case, limit = examples("signature-response-enrichment")
    background, up, down, first, second = re.search(
        r"背景 (\w+)，上升 (\w+)，下降 (\w+)，集合 (\w+) 和 (\w+)", case
    ).groups()
    hits, tails, adjusted = vectors(case)
    observed = []
    exact = []
    for members in (set(first), set(second)):
        for direction in (set(up), set(down)):
            overlap = len(members & direction)
            draws = list(combinations(background, len(direction)))
            observed.append(overlap)
            exact.append(sum(len(members.intersection(draw)) >= overlap for draw in draws) / len(draws))
    np.testing.assert_array_equal(observed, hits)
    np.testing.assert_allclose(exact, tails)
    np.testing.assert_allclose(false_discovery_control(exact), adjusted)
    omitted = false_discovery_control(tails[hits > 0])
    assert f"最小校正值变成 {Fraction(min(omitted))}" in limit


def test_annotation_excludes_unassigned_from_agreement():
    case, limit = examples("single-cell-annotation-review")
    assert "双方一致、同层冲突、双方未定" in case
    sizes = list(map(int, re.search(r"含 ([\d、]+) 个细胞", case)[1].split("、")))
    comparable = sizes[:-1]
    assert f"可比簇覆盖 {len(comparable)}/{len(sizes)}" in case
    assert f"可比簇一致 1/{len(comparable)}" in case
    assert f"加权一致 {sizes[0]}/{sum(comparable)}" in case
    assert "消除第二簇冲突" in limit and "不能据此宣称" in limit
