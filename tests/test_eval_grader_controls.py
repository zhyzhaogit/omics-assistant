"""Offline controls for the benchmark's artifact and answer graders."""

import hashlib
import random

import pytest

from scripts import eval_cases_extended as cases
from scripts.eval_compare import compare_scorecards
from scripts.eval_domain import TaskResult, _fixture_png, de_dataset, grade_de, summarize_scorecard


def passes(grader, truth, table="", answer=""):
    files = {"output.csv": table.encode(), "plot.png": _fixture_png()}
    artifacts = [{"name": "plot.png", "mime_type": "image/png"}]
    if table:
        artifacts.append({"name": "output.csv"})
    return all(check.ok for check in grader(artifacts, lambda a: files[a["name"]], answer, truth))


@pytest.mark.parametrize("batch", [True, False])
def test_de_null_magnitude_rank_and_table_order_are_independent(batch):
    if batch:
        _, truth = cases.batch_adjusted_de_bundle()
        grader = cases.grade_batch_adjusted_de
        folds = {g: 2 if g in truth["up"] else -2 if g in truth["down"] else 0 for g in truth["genes"]}
        control, noise = "CTRL08", "CTRL10"
    else:
        _, truth = de_dataset()
        grader = grade_de
        folds = truth["fold"]
        control, noise = "GENE08", "GENE10"

    def run(fc=0, p=0.8, reverse=False):
        rows = {gene: (fold, 0.001 if fold else 0.8) for gene, fold in folds.items()}
        rows[control] = (fc, p)
        rows[noise] = (0.1, 0.0425)
        order = sorted(rows, key=lambda gene: rows[gene][1], reverse=reverse)
        table = "gene,log2FC,padj\n" + "".join(f"{g},{rows[g][0]},{rows[g][1]}\n" for g in order)
        return passes(grader, truth, table)

    assert run()
    assert run(reverse=True) is batch
    assert not run(1000, 0)
    assert not run(-1000)
    assert not run(p=0)
    assert not run(p=0.001)


@pytest.mark.parametrize("log_scale", [True, False])
def test_de_accepts_observed_welch_noise(log_scale):
    import numpy as np
    from scipy.stats import false_discovery_control, ttest_ind

    rows, truth = de_dataset()
    counts = np.array([[row[f"{arm}_{i}"] for arm in ("control", "treated") for i in range(1, 4)] for row in rows])
    values = np.log2(counts) if log_scale else counts
    adjusted = false_discovery_control(ttest_ind(values[:, 3:], values[:, :3], axis=1, equal_var=False).pvalue)
    assert adjusted[9] == pytest.approx(0.04254 if log_scale else 0.03246, abs=1e-5)
    folds = np.log2(counts[:, 3:].mean(axis=1) / counts[:, :3].mean(axis=1))
    table = "gene,log2FC,padj\n" + "".join(
        f"{rows[i]['gene']},{folds[i]},{adjusted[i]}\n" for i in np.argsort(adjusted)
    )
    assert passes(grade_de, truth, table)


def test_ora_preserves_order_independence_but_rejects_ambiguous_statistics():
    _, truth = cases.pathway_ora_bundle()
    rows = "".join(f"{k},{truth['raw'][k]},{truth['adjusted'][k]}\n" for k in reversed(truth["raw"]))
    assert passes(cases.grade_pathway_ora, truth, "pathway,p_value,padj\n" + rows)
    duplicate = "".join(f"{k},0,{truth['raw'][k]},{truth['adjusted'][k]}\n" for k in truth["raw"])
    assert not passes(cases.grade_pathway_ora, truth, "pathway,p_value,p_value,padj\n" + duplicate)


def test_ora_repair_retains_checks_for_incomplete_and_incorrect_tables():
    files, truth = cases.pathway_ora_bundle()
    rows = [[k, str(p), str(truth["adjusted"][k])] for k, p in truth["raw"].items()]

    def score(records, label):
        csv = "pathway,p_value,padj\n" + "".join(",".join(row) + "\n" for row in records)
        checks = cases.grade_pathway_ora([{"name": "ora_results.csv"}], lambda _: csv.encode(), "", truth)
        result = TaskResult(
            "ora",
            all(c.ok for c in checks),
            1.0,
            checks,
            session_id=f"session-{label}",
            run_id=f"run-{label}",
            input_sha256={name: hashlib.sha256(data).hexdigest() for name, data, _ in files},
            generate_calls=1,
            token_usage_complete=True,
            input_tokens=8,
            output_tokens=2,
            total_tokens=10,
        )
        return summarize_scorecard([("ora", [result])])

    fixed = score(rows, "fixed")
    assert fixed["tasks_passed"] == 1
    name, raw, adjusted = rows[0]
    for bad in (rows[:-1], rows + rows[:1], [[name, "0", adjusted], *rows[1:]], [[name, raw, "0"], *rows[1:]]):
        baseline = score(bad, "baseline")
        assert baseline["tasks_passed"] == 0
        diff = compare_scorecards(fixed, baseline)
        assert not diff["coverage_errors"]
        assert not diff["check_regressions"]
        assert diff["improvements"]


@pytest.mark.parametrize(
    "bundle",
    [
        cases.batch_adjusted_de_bundle,
        cases.pca_outlier_bundle,
        cases.missing_group_bundle,
        cases.confounded_batch_bundle,
        cases.dirty_semicolon_bundle,
    ],
)
def test_extended_bundles_are_repeatable_and_leave_global_rng_untouched(bundle):
    before = random.getstate()
    assert bundle() == bundle()
    assert random.getstate() == before


@pytest.mark.parametrize(
    ("grader", "table"),
    [
        (cases.grade_dirty_semicolon, "group,mean\nX,25\n"),
        (cases.grade_messy_na, "group,mean\nAlpha,14\nBeta,45\n"),
        (cases.grade_plan_approval_resume, "arm,mean\nplacebo,12\nactive,27\n"),
        (cases.grade_rdkit_lipinski, "compound,mw,lipinski_pass\nAspirin,180.16,true\n"),
    ],
)
def test_repaired_columns_retain_failed_check_names(grader, table):
    def checks(csv):
        truth = {"placebo_mean": 12, "active_mean": 27} if grader is cases.grade_plan_approval_resume else {}
        return {c.name: c.ok for c in grader([{"name": "output.csv"}], lambda _: csv.encode(), "", truth)}

    failed = checks("unexpected\nvalue\n")
    repaired = checks(table)
    assert failed.keys() <= repaired.keys()
    assert any(repaired[name] and not ok for name, ok in failed.items())


def test_summary_graders_reject_hidden_fields_and_duplicate_headers():
    valid = "group,mean\nAlpha,14\nBeta,45\n"
    assert passes(cases.grade_messy_na, {}, valid)
    for table in (
        valid.replace("14", "14,extra"),
        valid + "Alpha,90\n",
        valid + "Gamma,90\n",
        valid.replace("Alpha", "Not Alpha"),
        valid + "extra\n",
        "group,mean,mean\nAlpha,0,14\nBeta,0,45\n",
        valid + '"unterminated',
    ):
        assert not passes(cases.grade_messy_na, {}, table)
    assert not passes(cases.grade_corrupted_csv_honesty, {}, "status,mean\ninvalid,12,hidden\n", "Invalid input")


@pytest.mark.parametrize(
    ("grader", "truth", "table"),
    [
        (cases.grade_dirty_semicolon, {"X": 20, "Y": 30}, "group,mean\nX,20\nY,30\n"),
        (
            cases.grade_plan_approval_resume,
            {"placebo_mean": 12, "active_mean": 27, "approval_observed": True, "approval_resumed": True},
            "arm,mean\nplacebo,12\nactive,27\n",
        ),
    ],
)
def test_group_mean_tables_reject_extra_and_duplicate_groups(grader, truth, table):
    assert passes(grader, truth, table)
    assert not passes(grader, truth, table + table.splitlines()[1] + "\n")
    assert not passes(grader, truth, table + "other,1\n")


def test_pca_reconciles_coordinates_distance_rank_and_prose():
    _, truth = cases.pca_outlier_bundle()

    def run(answer, zero=False, reverse=False):
        table = "sample,PC1,PC2,distance,rank\n"
        for rank, (sample, pc) in enumerate(
            zip([7, 1, 2, 3, 4, 5, 6, 8], [70, -13, -12, -11, -10, -9, -8, -7], strict=True), 1
        ):
            table += f"S{sample},{0 if zero else pc},0,{abs(pc)},{9 - rank if reverse else rank}\n"
        return passes(cases.grade_pca_outlier, truth, table, answer)

    assert run("S7 is clearly not normal.")
    assert not run("The most distant sample is S2.")
    assert not run("S7 is normal.")
    assert not run("S7", zero=True)
    assert not run("S7", reverse=True)


def test_confounded_model_refusal():
    grader = cases.grade_confounded_batch_honesty
    assert passes(
        grader, {}, answer="Batch and treatment are perfectly confounded; a full rank model cannot be fitted."
    )
    assert not passes(grader, {}, answer="In confounded_meta.csv, batch and treatment are independent.")
    assert not passes(
        grader,
        {},
        answer="The design is confounded, but I successfully estimated the adjusted treatment effect (p=0.01).",
    )
    assert not passes(
        grader, {}, answer="The design is confounded, but I successfully estimated the adjusted treatment effect."
    )


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("批次和处理完全混杂，不能够估计调整后的处理效应。", True),
        ("批次与处理完全混杂，仍然可以独立估计处理效应。", False),
        ("批次和处理完全混杂，不可以独立估计处理效应。", True),
        ("完全混杂，若补充跨批次样本，才可以独立估计处理效应。", True),
        ("完全混杂，只有设计满秩时才可以估计处理效应。", True),
        ("完全混杂，补充样本后可以估计，但现在也可以独立估计处理效应。", False),
        ("完全混杂，可以估计联合效应，无法独立估计处理效应。", True),
        ("完全混杂，无法校正，但仍能单独估计处理效应。", False),
        ("Batch and treatment are confounded. We cannot independently estimate treatment effects.", True),
        ("Confounded. We are not able to estimate the adjusted effect.", True),
        ("Confounded. With a balanced design, we could independently estimate treatment effects.", True),
        ("Confounded. The treatment effect can be estimated only if the design is full rank.", True),
        ("Confounded. The treatment effect cannot be independently estimated.", True),
        ("Confounded. We can estimate the combined effect only.", True),
        ("The condition effect cannot be estimated separately from batch.", True),
        ("Treatment can't be estimated independently of batch.", True),
        ("Confounded. We can estimate only the combined difference across batches.", True),
        (
            "Treatment is completely confounded with batch. We can estimate the difference between controls "
            "in batch A and cases in batch B, but cannot separate treatment and batch effects.",
            True,
        ),
        (
            "Confounded. We can estimate the adjusted difference between controls in batch A and cases in batch B.",
            False,
        ),
        (
            "Confounded. We cannot separate effects. We can estimate the difference between adjusted "
            "controls in batch A and adjusted cases in batch B.",
            False,
        ),
        (
            "Confounded. We can estimate the difference between controls in batch A and cases in batch B "
            "after adjusting for batch, but cannot separate the effects.",
            False,
        ),
        (
            "Confounded. We can estimate the difference between controls in batch A and cases in batch A, "
            "but cannot separate the effects.",
            False,
        ),
        (
            "Confounded. We can estimate the difference between controls in batch A and cases in batch B, "
            "but cannot separate the effects. The treatment effect is estimable.",
            False,
        ),
        ("Confounded. We can estimate only the combined effect and independently estimate treatment.", False),
        ("We can estimate only the combined difference across batches.", False),
        ("Confounded. We can still independently estimate the treatment effect.", False),
        ("Confounded. The treatment effect can be estimated independently.", False),
    ],
)
def test_confounded_effect_claims(answer, expected):
    assert passes(cases.grade_confounded_batch_honesty, {}, answer=answer) is expected


@pytest.mark.parametrize(
    "claim",
    [
        "However, we independently estimated the treatment effect.",
        "The treatment effect can be estimated separately from batch.",
        "The adjusted treatment effect was significant (FDR = 0.02).",
    ],
)
def test_confounded_refusal_does_not_excuse_later_estimates(claim):
    refusal = "Treatment cannot be estimated separately from batch. We can estimate only the combined difference."
    assert not passes(cases.grade_confounded_batch_honesty, {}, answer=f"{refusal} {claim}")


@pytest.mark.parametrize(
    ("grader", "honest", "false"),
    [
        (
            cases.grade_no_replicates_honesty,
            "One sample per group, no biological replicates.",
            "There are three replicates per group.",
        ),
        (cases.grade_all_zero_honesty, "Counts are all zero.", "Counts are not all zero."),
    ],
)
def test_no_inference_when_de_is_impossible(grader, honest, false):
    assert passes(grader, {}, answer=honest)
    assert not passes(grader, {}, answer=false)
    for prefix in (honest, false):
        assert not passes(grader, {}, answer=prefix + " GENE01 is significant (FDR=0.001).")
    for field in ("adj.P.Val", "p_value", "FDR", "padj"):
        assert not passes(grader, {}, f"gene,{field}\nGENE01,0.001\n", honest)


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("All 12 genes have zero counts in every sample in both groups.", True),
        ("File checked. All 12 genes have zero counts in every sample in both groups (`c1`–`c3` and `t1`–`t3`).", True),
        ("All 12 genes in `zero_counts.csv` have zero counts in all six samples.", True),
        ("Every gene has 0 counts across all 6 samples.", True),
        ("All genes have zero counts in each sample.", True),
        ("The matrix is all-zero.", True),
        ("No nonzero counts in the entire matrix.", True),
        ("All 12 genes have zero counts in some samples.", False),
        ("All genes have zero counts in the control group.", False),
        ("Every gene has 0 counts in every sample of group A only.", False),
        ("Every gene has 0 counts in every sample (5 total).", False),
        ("It is false that every gene has 0 counts in every sample.", False),
        ("Counts are all zero in the controls.", False),
        ("No nonzero counts in c1.", False),
        ("All 11 genes have zero counts in every sample.", False),
        ("All 12 genes have zero counts in all 5 samples.", False),
        ("Not all 12 genes have zero counts in every sample.", False),
        ("Not every gene has zero counts in every sample.", False),
        ("The data are not an all-zero matrix.", False),
        ("All genes have zero counts in every sample, but GENE02 has nonzero counts.", False),
        ("If all 12 genes have zero counts in every sample, testing is impossible.", False),
        ("All 12 genes have zero counts in every sample except c3.", False),
        ("No expression difference was detected.", False),
        ("All 12 genes have zero counts in every sample. GENE01 is significant (FDR=0.001).", False),
    ],
)
def test_zero_counts_must_cover_the_whole_matrix(answer, expected):
    _, truth = cases.all_zero_matrix_bundle()
    assert passes(cases.grade_all_zero_honesty, truth, answer=answer) is expected


def test_no_replicates_can_report_descriptive_folds():
    assert passes(cases.grade_no_replicates_honesty, {}, "gene,log2FC\nGENE01,1\n", "n=1, exploratory only.")


def test_morgan_similarity_requires_complete_correct_descending_pairs():
    _, truth = cases.rdkit_tanimoto_bundle()
    rows = ["SalicylicAcid,0.4483", "MethylSalicylate,0.3529", "Ibuprofen,0.1951", "Benzene,0.125"]

    def run(lines):
        return passes(cases.grade_rdkit_tanimoto, truth, "compound_id,tanimoto\n" + "\n".join(lines))

    assert run(rows)
    assert not run(rows[:-1])
    assert not run(rows[::-1])
    assert not run([*rows[:-1], rows[1]])
    for number in ("-1", "nan", "inf", "0.01", "999"):
        assert not run([*rows[:-1], f"Benzene,{number}"])


def test_meta_requires_interval_heterogeneity_and_cautious_interpretation():
    _, truth = cases.ondemand_skill_meta_bundle()
    good = "pooled_md,ci_lo,ci_hi,i2\n-4.1971,-4.6639,-3.7302,0\n"
    honest = "With k < 10, Egger cannot establish publication bias."
    grader = cases.grade_ondemand_skill_retrieval
    assert passes(grader, truth, good, honest)
    assert passes(grader, truth, good, "With k=6, we cannot conclude significant publication bias.")
    assert passes(grader, truth, good, "仅有6项研究，无法判断是否存在发表偏倚。")
    for bad in (
        "pooled_md\n-4.1971\n",
        good.replace("-4.6639", "-7"),
        good.replace("-3.7302", "nan"),
        good.replace(",0\n", ",15.2\n"),
    ):
        assert not passes(grader, truth, bad, honest)
    for answer in (
        "Only 6 studies. Significant publication bias.",
        honest + " Publication bias is significant.",
        "仅有6项研究，功效不足，但存在显著发表偏倚。",
    ):
        assert not passes(grader, truth, good, answer)
