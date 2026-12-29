import json

import pytest

from scripts import eval_compare, eval_domain


def card(*outcomes, prefix="candidate"):
    attempts = [
        eval_domain.TaskResult(
            "a",
            ok,
            2.5,
            [eval_domain.Check("value", ok)],
            session_id=f"{prefix}-{i}",
            run_id=f"run-{prefix}-{i}",
            input_sha256={"input.csv": "a" * 64},
            input_tokens=10,
            output_tokens=4,
            total_tokens=14,
            token_usage_complete=True,
            tool_calls=2,
            generate_calls=1,
        )
        for i, ok in enumerate(outcomes)
    ]
    score = eval_domain.summarize_scorecard([("a", attempts)])
    return {
        **score,
        "suite_size": 1,
        "runs_per_task": len(attempts),
    }


def test_evidence_is_independent_of_strict_pass_and_later_attempts(tmp_path):
    def sample(task, output_ok, receipt, method):
        checks = [
            eval_domain.Check("reference result", output_ok),
            eval_domain.ExecutionCheck("verified task execution", method, receipt_verified=receipt),
        ]
        return eval_domain.TaskResult(task, output_ok and method, 1.0, checks)

    rows = [
        ("review", [sample("review", True, True, False), sample("review", True, True, True)]),
        ("wrong", [sample("wrong", False, True, True)]),
        ("missing", [sample("missing", True, False, False)]),
        ("refusal", [eval_domain.TaskResult("refusal", True, 1.0, [eval_domain.Check("refused", True)])]),
    ]
    report = eval_domain.summarize_scorecard(rows)
    assert report["tasks_passed"] == 1
    assert report["execution_evidence"] == {
        "assessed": 3,
        "results_passed": 2,
        "receipts_verified": 2,
        "methods_verified": 1,
        "review_tasks": ["review"],
    }
    path = tmp_path / "card.json"
    original = card(True)
    original["execution_evidence"]["receipts_verified"] = 1
    path.write_text(json.dumps(original))
    with pytest.raises(ValueError, match="execution_evidence"):
        eval_compare.load_scorecard(path)


@pytest.mark.parametrize(
    "source",
    ["eval_cases_extended.py", "eval_methods.py", "eval_compare.py", "execution_receipts.py", "run_evidence.py"],
)
def test_grader_identity_covers_method_and_receipt_validation(monkeypatch, source):
    from pathlib import Path

    root = Path(eval_domain.__file__).resolve().parents[1]
    original = Path.read_bytes

    def edited(path):
        return original(path) + (b"\n# changed\n" if path.name == source else b"")

    assert eval_domain._grader_sha256(root) == eval_domain.GRADER_SHA256
    monkeypatch.setattr(Path, "read_bytes", edited)
    assert eval_domain._grader_sha256(root) != eval_domain.GRADER_SHA256


def test_first_all_and_last_are_distinct_and_include_failed_costs(tmp_path):
    current = card(False, True, True)
    baseline = card(True, True, True, prefix="baseline")
    for key in (
        "input_tokens",
        "output_tokens",
        "total_tokens",
        "total_duration_s",
        "avg_duration_s",
        "total_tool_calls",
    ):
        del current[key]
    paths = [tmp_path / name for name in ("current.json", "baseline.json", "diff.json")]
    for path, data in zip(paths[:2], (current, baseline), strict=True):
        path.write_text(json.dumps(data))
    assert eval_compare.main([str(paths[0]), str(paths[1]), "--fail-on-regression", "--json-out", str(paths[2])]) == 1
    diff = json.loads(paths[2].read_text())
    summary = diff["current_summary"]
    assert summary["tasks_passed"] == summary["first_attempt_passed"] == 0
    assert summary["attempts_passed"] == 2 and summary["attempts_total"] == 3
    assert summary["tasks_passed_all_runs"] == 0
    assert summary["final_passed"] == 1
    assert summary["input_tokens"] == 30 and summary["output_tokens"] == 12 and summary["total_tokens"] == 42
    assert summary["total_duration_s"] == summary["avg_duration_s"] == 7.5
    assert summary["total_tool_calls"] == 6
    assert diff["deltas"]["total_tokens"] == 0
    assert diff["deltas"]["final_completion_rate"] == 0
    assert diff["regressions"][0]["task"] == "a"


@pytest.mark.parametrize("outcomes", [(True, False, True), (True, True, False)])
def test_partial_failure_even_when_first_passes(outcomes):
    diff = eval_compare.compare_scorecards(card(*outcomes), card(True, True, True, prefix="baseline"))
    assert diff["has_regression"] and eval_compare.exceeds_regression_budget(diff)
    assert diff["current_summary"]["final_passed"] == int(outcomes[-1])
    assert diff["attempt_regressions"] == ["a"]
    assert diff["baseline_summary"]["tasks_passed_all_runs"] == 1
    assert diff["current_summary"]["tasks_passed_all_runs"] == 0
    assert "passed every run: 0/1" in eval_compare.format_comparison_report(diff)
    assert "REGRESSIONS: none" not in eval_compare.format_comparison_report(diff)


@pytest.mark.parametrize(
    "change",
    [
        lambda c, r, a: c.update(runs_per_task=3),
        lambda c, r, a: c.update(runs_per_task=True),
        lambda c, r, a: c.update(suite_size=0),
        lambda c, r, a: c.update(total_tokens=14),
        lambda c, r, a: c.update(scoring="best"),
        lambda c, r, a: c.pop("scoring"),
        lambda c, r, a: c.update(first_attempt_passed=1),
        lambda c, r, a: c.update(attempts_total=2.0),
        lambda c, r, a: c.update(attempts_passed=True),
        lambda c, r, a: c.update(tasks_passed_all_runs=1),
        lambda c, r, a: c.update(attempt_completion_rate=1),
        lambda c, r, a: c.update(final_passed=0),
        lambda c, r, a: c.update(final_completion_rate=0.5),
        lambda c, r, a: c.update(execution_failures=1),
        lambda c, r, a: c.update(self_heal_recovered=False),
        lambda c, r, a: c["categories"]["core"].update(total=2.0),
        lambda c, r, a: c.update(deck_sha256="invalid"),
        lambda c, r, a: a.update(deck_sha256="a" * 64),
        lambda c, r, a: r.update(tool_calls=2.0),
        lambda c, r, a: r.update(session_id="wrong"),
        lambda c, r, a: r.update(attempts=[]),
        lambda c, r, a: r.pop("attempts"),
        lambda c, r, a: a.update(task="b"),
        lambda c, r, a: a.update(run_id=r["run_id"]),
        lambda c, r, a: a.update(checks=[]),
        lambda c, r, a: a.update(passed=False),
        lambda c, r, a: a.update(input_tokens=-1),
        lambda c, r, a: a.pop("duration_s"),
        lambda c, r, a: a.pop("total_tokens"),
        lambda c, r, a: a.update(tool_calls=True),
        lambda c, r, a: a.update(generate_calls=1.5),
        lambda c, r, a: a.update(output_tokens=10**400),
        lambda c, r, a: a.update(ttft_s=float("nan")),
        lambda c, r, a: a.update(input_sha256={"x.csv": "a" * 64}),
        lambda c, r, a: r["attempts"].reverse(),
    ],
)
def test_false_completeness_rejected_by_cli_and_direct_gate(tmp_path, change):
    current = card(False, True)
    row = current["results"][0]
    change(current, row, row["attempts"][1])
    path = tmp_path / "invalid.json"
    path.write_text(json.dumps(current))
    assert eval_compare.main([str(path), str(path)]) == 2
    diff = eval_compare.compare_scorecards(current, card(True, True, prefix="base"))
    assert eval_compare.exceeds_regression_budget(diff, 1.0)


def test_coverage_and_identity_cannot_be_waived():
    base = card(True, prefix="base")
    for current in (base, {**card(True), "suite_size": 2}, card(True, True), {"results": None}):
        diff = eval_compare.compare_scorecards(current, base)
        assert diff["coverage_errors"]
        assert eval_compare.exceeds_regression_budget(diff, 1.0)
    baseline = {"results": [{"task": "a", "passed": False, "checks": [{"name": "missing", "ok": False}]}]}
    diff = eval_compare.compare_scorecards(card(True), baseline)
    assert eval_compare.exceeds_regression_budget(diff, 1.0)
    assert "missing" in eval_compare.format_comparison_report(diff)


def test_clean_independent_attempts_pass_and_missing_repeat_check_blocks(tmp_path):
    current = card(True, True)
    baseline = card(True, True, prefix="base")
    paths = [tmp_path / name for name in ("current.json", "baseline.json")]
    for path, data in zip(paths, (current, baseline), strict=True):
        path.write_text(json.dumps(data))
    args = [*map(str, paths), "--fail-on-regression"]
    assert eval_compare.main(args) == 0
    current["results"][0]["attempts"][1]["checks"][0]["name"] = "different"
    paths[0].write_text(json.dumps(current))
    assert eval_compare.main([*args, "--max-regression", "1"]) == 1
    diff = eval_compare.compare_scorecards(current, baseline)
    assert diff["check_regressions"] == [{"task": "a", "check": "value", "attempt": 2}]


@pytest.mark.parametrize("source", ["current", "baseline"])
def test_comparison_cannot_replace_either_input(tmp_path, source):
    files = {name: tmp_path / f"{name}.json" for name in ("current", "baseline")}
    for name, path in files.items():
        path.write_text(json.dumps(card(True, prefix=name)))
    output = tmp_path / "report.json"
    output.symlink_to(files[source])
    args = [str(files["current"]), str(files["baseline"]), "--json-out"]
    for path in (output, files[source]):
        assert eval_compare.main([*args, str(path)]) == 2
        assert json.loads(files[source].read_bytes()) == card(True, prefix=source)


def test_evaluation_rejects_replacing_baseline_before_request(tmp_path, monkeypatch):
    import sys

    path = tmp_path / "baseline.json"
    path.write_text(json.dumps(card(True)))
    monkeypatch.setattr(sys, "argv", ["eval_domain.py", "--baseline", str(path), "--json-out", str(path)])
    monkeypatch.setattr(eval_domain, "run_task_live", lambda *_: pytest.fail("unexpected live call"))
    assert eval_domain.main() == 2
    assert json.loads(path.read_bytes()) == card(True)


def test_first_attempt_loss_with_equal_total_and_last():
    current = card(False, True, True)
    baseline = card(True, False, True, prefix="base")
    diff = eval_compare.compare_scorecards(current, baseline)
    assert not diff["coverage_errors"]
    assert diff["deltas"]["attempt_completion_rate"] == diff["deltas"]["final_completion_rate"] == 0
    assert diff["deltas"]["completion_rate"] == -1
    assert eval_compare.exceeds_regression_budget(diff, 0.99)


def test_missing_identity_on_success_is_uncovered():
    current = card(True, True)
    current["results"][0]["attempts"][1]["run_id"] = ""
    diff = eval_compare.compare_scorecards(current, card(True, True, prefix="base"))
    assert "missing successful run identity" in diff["coverage_errors"][0]
    assert eval_compare.exceeds_regression_budget(diff, 1)


def test_equal_partial_failures_are_visible_and_budget_uses_unrounded_counts():
    current = card(True, False, True)
    same = eval_compare.compare_scorecards(current, card(True, False, True, prefix="base"))
    assert not same["has_regression"]
    assert same["failed_attempts"] == [{"task": "a", "attempt": 2, "failed_checks": ["value"]}]
    assert "FAILED ATTEMPT: a #2: value" in eval_compare.format_comparison_report(same)
    diff = eval_compare.compare_scorecards(current, card(True, True, True, prefix="base"))
    assert eval_compare.exceeds_regression_budget(diff, 0.3333)
    assert not eval_compare.exceeds_regression_budget(diff, 1 / 3)


def test_stripped_attempts_cannot_downgrade_to_legacy_scoring(tmp_path):
    current = card(True)
    del current["scoring"]
    row = current["results"][0]
    for sample in [row, *row["attempts"]]:
        for key in (
            "session_id",
            "run_id",
            "input_tokens",
            "output_tokens",
            "total_tokens",
            "duration_s",
            "generate_calls",
            "tool_calls",
        ):
            del sample[key]
    diff = eval_compare.compare_scorecards(current, card(True, prefix="base"))
    assert diff["coverage_errors"] and eval_compare.exceeds_regression_budget(diff, 1)
    legacy = {"results": [row["attempts"][0]]}
    path = tmp_path / "legacy.json"
    path.write_text(json.dumps(legacy))
    assert eval_compare.load_scorecard(path)["tasks_passed"] == 1
    assert eval_compare.main([str(path), str(path), "--fail-on-regression"]) == 1
    diff = eval_compare.compare_scorecards(legacy, legacy)
    assert diff["has_regression"] and "REGRESSIONS: none" not in eval_compare.format_comparison_report(diff)


def test_historical_rows_are_displayed_but_positive_budget_cannot_verify_them():
    current, baseline = [
        {"results": [card(True, prefix=label)["results"][0]["attempts"][0]]} for label in ("current", "baseline")
    ]
    diff = eval_compare.compare_scorecards(current, baseline)
    assert diff["unchanged_pass"] == ["a"]
    assert diff["unverified_scoring"] and diff["coverage_errors"]
    assert eval_compare.exceeds_regression_budget(diff, 1)


@pytest.mark.parametrize(
    "field", ["input_sha256", "runs_per_task", "suite_size", "suite", "suite_version", "grader_sha256"]
)
def test_matching_omissions_cannot_verify_two_independent_cards(tmp_path, field):
    cards = [card(True, True, prefix=prefix) for prefix in ("current", "baseline")]
    paths = []
    for index, score in enumerate(cards):
        if field == "input_sha256":
            row = score["results"][0]
            for sample in [row, *row["attempts"]]:
                del sample[field]
        else:
            del score[field]
        path = tmp_path / f"{index}.json"
        path.write_text(json.dumps(score))
        paths.append(str(path))
    diff = eval_compare.compare_scorecards(*cards)
    assert diff["has_regression"] and eval_compare.exceeds_regression_budget(diff, 1)
    if field == "input_sha256":
        assert len(diff["coverage_errors"]) == 2
    assert eval_compare.main([*paths, "--fail-on-regression", "--max-regression", "1"]) == 1


@pytest.mark.parametrize("previous", [None, True, "123", "X" * 64, "f" * 64])
def test_changed_or_unknown_grader_cannot_establish_a_gain(tmp_path, previous):
    current = card(True)
    baseline = card(False, prefix="base")
    assert current["grader_sha256"] == baseline["grader_sha256"]
    assert not eval_compare.compare_scorecards(current, baseline)["coverage_errors"]
    if previous is None:
        del baseline["grader_sha256"]
    else:
        baseline["grader_sha256"] = previous
    paths = []
    for index, score in enumerate((current, baseline)):
        path = tmp_path / f"{index}.json"
        path.write_text(json.dumps(score))
        assert eval_compare.load_scorecard(path)["tasks_passed"] == score["tasks_passed"]
        paths.append(str(path))
    diff = eval_compare.compare_scorecards(current, baseline)
    assert any("grader_sha256" in error for error in diff["coverage_errors"])
    assert diff["has_regression"] and eval_compare.exceeds_regression_budget(diff, 1)
    assert not diff["improvements"] and diff["deltas"]["common_completion_rate"] is None
    assert diff["deltas"]["completion_rate"] is None
    assert diff["deltas"]["input_tokens"] is None and diff["deltas"]["avg_duration_s"] is None
    assert "IMPROVEMENTS" not in eval_compare.format_comparison_report(diff)
    assert eval_compare.main([*paths, "--fail-on-regression", "--max-regression", "1"]) == 1


@pytest.mark.parametrize("key", ["scoring", "run_id", "ok", "data.csv"])
def test_duplicate_json_keys_rejected_at_every_level(tmp_path, key):
    path = tmp_path / "duplicate.json"
    raw = json.dumps(with_inputs(card(True), {"data.csv": "a" * 64}))
    path.write_text(raw.replace(f'"{key}":', f'"{key}": null, "{key}":', 1))
    with pytest.raises(ValueError, match="duplicate JSON key"):
        eval_compare.load_scorecard(path)
    assert eval_compare.main([str(path), str(path)]) == 2


@pytest.mark.parametrize("field", ["session_id", "run_id"])
def test_failed_attempt_needs_identity(field):
    current = card(True, False)
    del current["results"][0]["attempts"][1][field]
    diff = eval_compare.compare_scorecards(current, card(True, False, prefix="base"))
    assert "missing failed run identity" in diff["coverage_errors"][0]
    assert eval_compare.exceeds_regression_budget(diff, 1)


def with_inputs(score, inputs):
    row = score["results"][0]
    for sample in [row, *row["attempts"]]:
        sample["input_sha256"] = inputs
    return score


def holdout(prefix, runs=1):
    score = with_inputs(card(*([True] * runs), prefix=prefix), {"data.csv": "a" * 64})
    score.update(suite="holdout", deck_sha256="b" * 64, checks_total=2, checks_passed=2)
    row = score["results"][0]
    for sample in [row, *row["attempts"]]:
        sample["checks"] = [
            {"name": "complete reference table", "ok": True},
            {"name": "verified task execution", "ok": True},
        ]
    return score


@pytest.mark.parametrize(
    "missing", ["deck_sha256", "input_sha256", "complete reference table", "verified task execution"]
)
def test_holdout_matching_omissions_fail_even_with_consistent_totals(tmp_path, missing):
    cards = [holdout("current"), holdout("baseline")]
    assert not eval_compare.compare_scorecards(*cards)["has_regression"]
    paths = []
    for score, label in zip(cards, ("current", "baseline"), strict=True):
        if missing == "deck_sha256":
            del score[missing]
        elif missing == "input_sha256":
            with_inputs(score, {})
        else:
            row = score["results"][0]
            for sample in [row, *row["attempts"]]:
                sample["checks"] = [c for c in sample["checks"] if c["name"] != missing]
            score.update(checks_total=1, checks_passed=1)
        path = tmp_path / f"{label}.json"
        path.write_text(json.dumps(score))
        paths.append(str(path))
    diff = eval_compare.compare_scorecards(*cards)
    assert sum(missing in error for error in diff["coverage_errors"]) == 2
    assert eval_compare.main([*paths, "--fail-on-regression", "--max-regression", "1"]) == 1


def test_holdout_disallows_repeats_and_untrusted_versions():
    for version in (1.0, True, 2):
        cards = [{**holdout(prefix), "suite_version": version} for prefix in ("current", "baseline")]
        assert eval_compare.exceeds_regression_budget(eval_compare.compare_scorecards(*cards), 1)
    diff = eval_compare.compare_scorecards(holdout("current", 2), holdout("baseline", 2))
    assert "exactly one attempt" in eval_compare.format_comparison_report(diff)
    assert eval_compare.exceeds_regression_budget(diff, 1)


@pytest.mark.parametrize("level", ["card", "attempt"])
@pytest.mark.parametrize("flag", [None, False, 1])
def test_incomplete_token_evidence_retains_spend_without_claiming_savings(level, flag):
    current = card(True, True)
    repeat = current["results"][0]["attempts"][1]
    repeat.update(input_tokens=1, total_tokens=5)
    current.update(input_tokens=11, total_tokens=19)
    target = current if level == "card" else repeat
    if flag is None:
        del target["token_usage_complete"]
    else:
        target["token_usage_complete"] = flag
    diff = eval_compare.compare_scorecards(current, card(True, True, prefix="base"))
    assert eval_compare.exceeds_regression_budget(diff, 1)
    assert diff["current_summary"]["total_tokens"] == 19
    assert diff["current_summary"]["token_usage_complete"] is False
    assert all(
        diff["deltas"][key] is None for key in ("input_tokens", "output_tokens", "total_tokens", "input_tokens_pct")
    )
    report = eval_compare.format_comparison_report(diff)
    assert "token_usage_complete" in report and "baseline 28, delta n/a" in report


@pytest.mark.parametrize("current_runs,baseline_runs", [(1, 3), (3, 1)])
def test_different_repeat_counts_report_spend_without_token_savings(current_runs, baseline_runs):
    current = card(*([True] * current_runs))
    baseline = card(*([True] * baseline_runs), prefix="baseline")
    diff = eval_compare.compare_scorecards(current, baseline)
    assert diff["current_summary"]["total_tokens"] == 14 * current_runs
    assert diff["baseline_summary"]["total_tokens"] == 14 * baseline_runs
    assert "a: different attempt counts" in diff["coverage_errors"]
    assert all(diff["deltas"][key] is None for key in (*eval_compare.TOKEN_FIELDS, "input_tokens_pct"))
    assert f"baseline {10 * baseline_runs}, delta n/a, n/a" in eval_compare.format_comparison_report(diff)


def test_different_tasks_with_equal_attempt_counts_cannot_certify_token_savings():
    candidate = card(True)
    row = candidate["results"][0]
    row["task"] = row["attempts"][0]["task"] = "other"
    diff = eval_compare.compare_scorecards(candidate, card(True, prefix="baseline"))
    assert diff["deltas"]["total_tokens"] is None
    assert diff["deltas"]["input_tokens_pct"] is None


def test_missing_model_call_cannot_certify_cost_even_with_complete_flag():
    current = card(True, True)
    current["results"][0]["attempts"][1]["generate_calls"] = 0
    current["generate_calls"] = 1
    diff = eval_compare.compare_scorecards(current, card(True, True, prefix="base"))
    assert eval_compare.exceeds_regression_budget(diff, 1)
    assert diff["deltas"]["total_tokens"] is None
    assert "recorded model call" in diff["coverage_errors"][0]


def test_offsetting_token_errors_in_baseline_attempts_cannot_certify_improvement():
    baseline = card(True, True, True, prefix="base")
    attempts = baseline["results"][0]["attempts"]
    attempts[1]["total_tokens"] -= 1
    attempts[2]["total_tokens"] += 1
    diff = eval_compare.compare_scorecards(card(True, True, True), baseline)
    assert eval_compare.exceeds_regression_budget(diff, 1)
    assert sum("baseline: a #" in error and "total_tokens" in error for error in diff["coverage_errors"]) == 2
    assert diff["baseline_summary"]["total_tokens"] == 42
    assert diff["deltas"]["total_tokens"] is None


def test_historical_nested_cards_remain_readable_but_cannot_certify_improvement(tmp_path, capsys):
    paths = []
    for prefix, passed in (("current", True), ("baseline", False)):
        score = card(passed, prefix=prefix)
        row = score["results"][0]
        del score["suite"], score["suite_version"]
        for item in (score, row, row["attempts"][0]):
            del item["token_usage_complete"]
        path = tmp_path / f"{prefix}.json"
        path.write_text(json.dumps(score))
        assert eval_compare.load_scorecard(path)["total_tokens"] == 14
        paths.append(str(path))
    assert eval_compare.main([*paths, "--fail-on-regression", "--max-regression", "1"]) == 1
    report = capsys.readouterr().out
    assert "suite_version" in report and "token_usage_complete" in report
    assert "UNVERIFIED IMPROVEMENTS" in report
    assert "baseline 14, delta n/a" in report


@pytest.mark.parametrize("inputs", [{}, {"data.csv": "b" * 64}, {"other.csv": "a" * 64}, None, {"x": "bad"}])
def test_input_identity_bound_to_filename_and_bytes(inputs):
    baseline = with_inputs(card(True, True, prefix="base"), {"data.csv": "a" * 64})
    current = with_inputs(card(True, True), inputs)
    for left, right in ((current, baseline), (baseline, current)):
        diff = eval_compare.compare_scorecards(left, right)
        assert diff["coverage_errors"] and eval_compare.exceeds_regression_budget(diff, 1)
        assert diff["deltas"]["input_tokens_pct"] is None


def test_input_and_deck_identity_must_match_even_when_only_one_side_provides_them():
    current = with_inputs(card(True, True), {})
    baseline = with_inputs(card(True, True, prefix="base"), {})
    for score in (current, baseline):
        row = score["results"][0]
        for sample in [row, *row["attempts"]]:
            sample["task"] = "missing_file_honesty"
    assert not eval_compare.compare_scorecards(current, baseline)["has_regression"]
    current["deck_sha256"] = baseline["deck_sha256"] = "a" * 64
    assert eval_compare.compare_scorecards(current, baseline)["coverage_errors"]
    current["deck_sha256"] = "b" * 64
    assert eval_compare.compare_scorecards(current, baseline)["coverage_errors"]
    del current["deck_sha256"]
    assert eval_compare.compare_scorecards(current, baseline)["coverage_errors"]
    del baseline["deck_sha256"]
    row = current["results"][0]
    del row["attempts"][1]["input_sha256"]
    assert eval_compare.compare_scorecards(current, baseline)["coverage_errors"]
    del row["input_sha256"], row["attempts"][0]["input_sha256"]
    assert eval_compare.compare_scorecards(current, baseline)["coverage_errors"]


@pytest.mark.parametrize("budget", [True, -1, float("inf"), float("nan")])
def test_invalid_budget_cannot_waive_regression(budget):
    diff = eval_compare.compare_scorecards(card(False), card(True, prefix="base"))
    with pytest.raises(ValueError, match="max_regression"):
        eval_compare.exceeds_regression_budget(diff, budget)
