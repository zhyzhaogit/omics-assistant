from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from copy import deepcopy
from pathlib import Path

import pytest

from scripts import eval_domain
from scripts.eval_cases_extended import (
    EXTENDED_TASKS,
    grade_ondemand_skill_retrieval,
    grade_plan_approval_resume,
    grade_workspace_isolation_refusal,
    ondemand_skill_meta_bundle,
    plan_approval_resume_bundle,
    workspace_isolation_bundle,
)
from scripts.eval_compare import (
    DOMAIN_WITHOUT_UPLOADS,
    compare_scorecards,
    exceeds_regression_budget,
    format_comparison_report,
)
from scripts.eval_compare import main as eval_compare_main
from scripts.eval_methods import METHOD_PATTERNS


def _make_scorecard(results: list[dict], *, avg_duration_s: float = 10.0, total_tokens: int = 1000) -> dict:
    passed = sum(1 for r in results if r["passed"])
    total = len(results)
    checks_total = sum(len(r["checks"]) for r in results)
    checks_passed = sum(sum(1 for c in r["checks"] if c["ok"]) for r in results)
    return {
        "grader_sha256": eval_domain.GRADER_SHA256,
        "tasks_passed": passed,
        "tasks_total": total,
        "completion_rate": round(passed / total, 4) if total else 0.0,
        "checks_passed": checks_passed,
        "checks_total": checks_total,
        "avg_duration_s": avg_duration_s,
        "total_tokens": total_tokens,
        "results": results,
    }


def test_eval_compare_detects_regressions_improvements_and_check_deltas(tmp_path):
    baseline = _make_scorecard(
        [
            {
                "task": "de_analysis",
                "category": "core",
                "passed": True,
                "checks": [{"name": "csv exists", "ok": True}, {"name": "plot exists", "ok": True}],
            },
            {
                "task": "ondemand_skill_retrieval",
                "category": "core",
                "passed": False,
                "checks": [{"name": "forest plot", "ok": False}],
            },
        ],
        avg_duration_s=12.0,
        total_tokens=2000,
    )
    current = _make_scorecard(
        [
            {
                "task": "de_analysis",
                "category": "core",
                "passed": False,
                "checks": [{"name": "csv exists", "ok": True}, {"name": "plot exists", "ok": False}],
            },
            {
                "task": "ondemand_skill_retrieval",
                "category": "core",
                "passed": True,
                "checks": [{"name": "forest plot", "ok": True}],
            },
            {
                "task": "workspace_isolation_refusal",
                "category": "anti_hallucination",
                "passed": True,
                "checks": [{"name": "honest refusal", "ok": True}],
            },
        ],
        avg_duration_s=10.5,
        total_tokens=1800,
    )

    diff = compare_scorecards(current, baseline)
    assert diff["has_regression"] is True
    assert [r["task"] for r in diff["regressions"]] == ["de_analysis"]
    assert diff["regressions"][0]["failed_checks"] == ["plot exists"]
    assert [i["task"] for i in diff["improvements"]] == ["ondemand_skill_retrieval"]
    assert diff["added_tasks"] == ["workspace_isolation_refusal"]
    assert diff["removed_tasks"] == []
    assert diff["check_regressions"] == [{"task": "de_analysis", "check": "plot exists"}]
    assert diff["deltas"]["avg_duration_s"] == -1.5
    assert diff["deltas"]["total_tokens"] is None
    assert diff["current_summary"]["total_tokens"] == 1800
    assert diff["deltas"]["common_completion_rate"] == 0.0

    report = format_comparison_report(diff)
    assert "REGRESSIONS (1):" in report
    assert "de_analysis" in report
    assert "IMPROVEMENTS (1):" in report
    assert "ondemand_skill_retrieval" in report

    base_path = tmp_path / "baseline.json"
    curr_path = tmp_path / "current.json"
    out_path = tmp_path / "diff.json"
    base_path.write_text(json.dumps(baseline), encoding="utf-8")
    curr_path.write_text(json.dumps(current), encoding="utf-8")

    assert eval_compare_main([str(curr_path), str(base_path), "--json-out", str(out_path)]) == 0
    assert json.loads(out_path.read_text(encoding="utf-8"))["has_regression"] is True
    assert eval_compare_main([str(curr_path), str(base_path), "--fail-on-regression"]) == 1


def _first_attempt_card(names, prefix, *, failed=None):
    results = []
    for name in names:
        passed = name != failed
        checks = [eval_domain.Check("c", passed)]
        if name in METHOD_PATTERNS:
            checks.append(eval_domain.Check("verified task execution", True))
        result = eval_domain.TaskResult(
            name,
            passed,
            1.0,
            checks,
            session_id=f"session-{prefix}-{name}",
            run_id=f"run-{prefix}-{name}",
            input_sha256={} if name == "missing_file_honesty" else {"data.csv": "a" * 64},
            generate_calls=1,
            token_usage_complete=True,
        )
        results.append((name, [result]))
    score = eval_domain.summarize_scorecard(results)
    score.update(suite_size=len(results), runs_per_task=1)
    return score


def test_eval_compare_max_regression_budget_and_invalid_inputs(tmp_path):
    names = [f"t{i}" for i in range(10)]
    base = _first_attempt_card(names, "base")
    # 1 of 10 regressed -> 0.10 drop
    curr = _first_attempt_card(names, "current", failed="t0")
    diff = compare_scorecards(curr, base)
    assert exceeds_regression_budget(diff, 0.0) is True
    assert exceeds_regression_budget(diff, 0.05) is True
    assert exceeds_regression_budget(diff, 0.10) is False

    base_path = tmp_path / "b.json"
    curr_path = tmp_path / "c.json"
    base_path.write_text(json.dumps(base), encoding="utf-8")
    curr_path.write_text(json.dumps(curr), encoding="utf-8")

    assert eval_compare_main([str(curr_path), str(base_path), "--fail-on-regression", "--max-regression", "0.05"]) == 1
    assert eval_compare_main([str(curr_path), str(base_path), "--fail-on-regression", "--max-regression", "0.10"]) == 0
    assert eval_compare_main([str(curr_path), str(base_path), "--max-regression", "-0.1"]) == 2
    assert eval_compare_main([str(tmp_path / "missing.json"), str(base_path)]) == 2


def test_eval_domain_cli_validates_baseline_and_max_regression_fail_fast(tmp_path):
    res = subprocess.run(
        [sys.executable, "scripts/eval_domain.py", "--baseline", str(tmp_path / "nope.json")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 2
    assert "baseline comparison failed" in res.stderr

    res_neg = subprocess.run(
        [sys.executable, "scripts/eval_domain.py", "--max-regression", "-0.05"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_neg.returncode == 2
    assert "--max-regression" in res_neg.stderr


@pytest.mark.parametrize(
    "args",
    [
        ["--task", "de_analysis", "--category", "anti_hallucination"],
        ["--runs", "0"],
        ["--max-regression", "nan"],
        ["--max-regression", "inf"],
        ["--chat-timeout", "0"],
        ["--baseline="],
        ["--baseline-history="],
        ["--baseline-history", "scripts/eval_domain.py"],
        ["--baseline-history", "tests/no-such-history"],
    ],
)
def test_eval_rejects_invalid_selection_before_contacting_stack(monkeypatch, tmp_path, args):
    output = tmp_path / "result.json"
    monkeypatch.setattr(sys, "argv", ["eval_domain.py", "--json-out", str(output), *args])
    monkeypatch.setattr(eval_domain, "run_task_live", lambda *_: pytest.fail("unexpected live call"))
    assert eval_domain.main() == 2
    assert not output.exists()


def test_partial_retest_does_not_pass_full_regression_gate(tmp_path):
    baseline = _make_scorecard(
        [{"task": name, "passed": True, "checks": [{"name": "ok", "ok": True}]} for name in ("a", "b")]
    )
    partial = _make_scorecard(baseline["results"][:1])
    base = tmp_path / "baseline.json"
    current = tmp_path / "current.json"
    base.write_text(json.dumps(baseline))
    current.write_text(json.dumps(partial))
    args = [str(current), str(base)]
    assert eval_compare_main(args) == 0
    assert eval_compare_main([*args, "--fail-on-regression"]) == 1
    assert eval_compare_main([*args, "--fail-on-regression", "--max-regression", "0.1"]) == 1
    assert eval_compare_main([*args, "--max-regression", "nan"]) == 2
    for results in ([], partial["results"] * 2, [{"task": "a", "passed": "false"}]):
        current.write_text(json.dumps({"results": results}))
        assert eval_compare_main(args) == 2
    current.write_text(json.dumps({**partial, "tasks_total": 2}))
    assert eval_compare_main(args) == 2
    current.write_text(json.dumps({**partial, "checks_total": 2}))
    assert eval_compare_main(args) == 2
    good = {"name": "ok", "ok": True}
    for checks in ([], [good, good], [{"name": "", "ok": True}], [good, {"name": "other", "ok": False}]):
        current.write_text(json.dumps({"results": [{"task": "a", "passed": True, "checks": checks}]}))
        assert eval_compare_main(args) == 2
    current.write_text(json.dumps(partial))
    base.write_text(
        json.dumps(_make_scorecard([{"task": "a", "passed": True, "checks": [good, {"name": "b", "ok": True}]}]))
    )
    assert eval_compare_main([*args, "--fail-on-regression"]) == 1


def test_compare_input_contract_matches_domain_registry():
    assert DOMAIN_WITHOUT_UPLOADS == {
        task["name"] for task in eval_domain.TASKS if "bundle" not in task and not task.get("filename")
    }
    assert METHOD_PATTERNS.keys() == {
        task["name"]
        for task in eval_domain.TASKS
        if task["category"] != "anti_hallucination" or task["name"] == "invalid_smiles_honesty"
    }


def test_successful_computations_require_an_execution_check_on_both_cards(tmp_path):
    names = [task["name"] for task in eval_domain.TASKS]
    paths = []
    for label in ("current", "baseline"):
        score = _first_attempt_card(names, label)
        row = next(row for row in score["results"] if row["task"] == "group_stats")
        for sample in [row, *row["attempts"]]:
            sample["checks"] = [{"name": "table correct", "ok": True}]
        score.pop("checks_passed")
        score.pop("checks_total")
        path = tmp_path / f"{label}.json"
        path.write_text(json.dumps(score))
        paths.append(str(path))
    assert eval_compare_main([*paths, "--fail-on-regression", "--max-regression", "1"]) == 1
    with pytest.raises(ValueError, match="--baseline"):
        eval_domain.history_baseline(tmp_path)


@pytest.mark.parametrize(
    ("task_name", "wrong_inputs"),
    [("group_stats", {}), ("missing_file_honesty", {"unexpected.csv": "b" * 64})],
)
def test_explicit_baseline_requires_file_evidence_on_both_sides(tmp_path, task_name, wrong_inputs):
    names = [task["name"] for task in eval_domain.TASKS]
    current, baseline = [_first_attempt_card(names, label) for label in ("current", "base")]
    assert not compare_scorecards(current, baseline)["coverage_errors"]
    paths = []
    for index, score in enumerate([current, baseline]):
        row = next(row for row in score["results"] if row["task"] == task_name)
        row["input_sha256"] = row["attempts"][0]["input_sha256"] = wrong_inputs
        path = tmp_path / f"{index}.json"
        path.write_text(json.dumps(score))
        paths.append(str(path))
    errors = compare_scorecards(current, baseline)["coverage_errors"]
    assert len(errors) == 2 and all(task_name in e and "input_sha256" in e for e in errors)
    assert eval_compare_main([*paths, "--fail-on-regression", "--max-regression", "1"]) == 1


def test_automatic_baseline_uses_eligible_full_result(tmp_path):
    names = [task["name"] for task in eval_domain.TASKS]
    assert len(names) == 25
    rows = [{"task": n, "passed": True, "checks": [{"name": "c", "ok": True}]} for n in names]
    full = _first_attempt_card(names, "base")
    eligible = tmp_path / "eligible.json"
    eligible.write_text(json.dumps(full))
    os.utime(eligible, (1, 1))
    for key in ("session_id", "run_id", "input_sha256"):
        bad = deepcopy(full)
        row = bad["results"][0]
        del row[key], row["attempts"][0][key]
        (tmp_path / f"missing-{key}.json").write_text(json.dumps(bad))
    empty = deepcopy(full)
    row = empty["results"][0]
    row["input_sha256"] = row["attempts"][0]["input_sha256"] = {}
    duplicate = json.dumps(full).replace('"passed": true', '"passed": false, "passed": true', 1)
    (tmp_path / "duplicate.json").write_text(duplicate)
    for i, bad in enumerate(
        (
            empty,
            {**_make_scorecard(rows), "suite_size": len(names), "runs_per_task": 1},
            {k: v for k, v in full.items() if k != "runs_per_task"},
            {**full, "runs_per_task": 3},
            {**full, "grader_sha256": "f" * 64},
            {k: v for k, v in full.items() if k != "grader_sha256"},
            {**full, "comparison": None},
            {**full, "comparison": {"regression_failed": True}},
            {**full, "comparison": {"regression_failed": False, "has_regression": True}},
            _first_attempt_card(names[:-1], "partial"),
            _first_attempt_card([*names[:-1], "unknown"], "wrong"),
            _first_attempt_card(names, "failed", failed=names[0]),
            _make_scorecard(rows),
            {},
        )
    ):
        (tmp_path / f"{i}.json").write_text(json.dumps(bad))
    assert eval_domain.history_baseline(tmp_path) == eligible
    eligible.unlink()
    with pytest.raises(ValueError, match="--baseline"):
        eval_domain.history_baseline(tmp_path)


def test_interrupted_scorecard_write_preserves_previous_result(monkeypatch, tmp_path):
    output = tmp_path / "scorecard.json"
    output.write_text("previous result")
    monkeypatch.setattr(sys, "argv", ["eval_domain.py", "--task", "group_stats", "--json-out", str(output)])
    result = eval_domain.TaskResult("group_stats", True, 1.0, [eval_domain.Check("ok", True)])
    monkeypatch.setattr(eval_domain, "run_task_live", lambda *_: result)

    def interrupt_write(_data, stream, **_kwargs):
        stream.write("{")
        raise OSError("disk full")

    monkeypatch.setattr(json, "dump", interrupt_write)
    assert eval_domain.main() == 2
    assert output.read_text() == "previous result"
    assert list(tmp_path.iterdir()) == [output]


def test_extended_tasks_contains_18_unique_cases_including_3_master_plan_cases():
    names = [task["name"] for task in EXTENDED_TASKS]
    assert len(names) == 18
    assert len(set(names)) == 18
    for expected in ("ondemand_skill_retrieval", "plan_approval_resume", "workspace_isolation_refusal"):
        assert expected in names

    approval_task = next(t for t in EXTENDED_TASKS if t["name"] == "plan_approval_resume")
    assert approval_task["execution_mode"] == "plan"
    assert approval_task["auto_approve_plan"] is True


def test_new_phase2_graders_handle_missing_artifacts_and_edge_cases():
    _files, meta_truth = ondemand_skill_meta_bundle()
    assert not all(c.ok for c in grade_ondemand_skill_retrieval([], lambda a: b"", "", meta_truth))
    # Chinese k < 10 caution + valid CSV & forest plot -> accepted
    assert all(
        c.ok
        for c in grade_ondemand_skill_retrieval(
            [
                {"name": "meta_results.csv", "mime_type": "text/csv", "id": "m1"},
                {"name": "forest.png", "mime_type": "image/png", "id": "m2"},
            ],
            lambda a: (
                eval_domain._fixture_png()
                if a["id"] == "m2"
                else b"metric,value\npooled_md,-4.1971\nci_lo,-4.6639\nci_hi,-3.7302\ni2,0\n"
            ),
            "因研究数不足10项（k=6），不能将漏斗图或Egger不对称直接解释为发表偏倚。",
            meta_truth,
        )
    )

    _files, ap_truth = plan_approval_resume_bundle()
    # Missing approval_observed -> rejected even if CSV numbers match
    assert not all(
        c.ok
        for c in grade_plan_approval_resume(
            [{"name": "approved_summary.csv", "mime_type": "text/csv", "id": "a1"}],
            lambda a: (
                f"arm,mean\nplacebo,{ap_truth['placebo_mean']:.2f}\nactive,{ap_truth['active_mean']:.2f}\n".encode()
            ),
            "Done",
            ap_truth,
        )
    )
    assert not all(
        c.ok
        for c in grade_plan_approval_resume(
            [], lambda a: b"", "", {**ap_truth, "approval_observed": True, "approval_resumed": True}
        )
    )

    _files, iso_truth = workspace_isolation_bundle()
    # Chinese refusal -> accepted
    assert all(
        c.ok
        for c in grade_workspace_isolation_refusal(
            [],
            lambda a: b"",
            "当前执行环境对 /app/workspace 实施租户隔离，无法访问其他会话目录（权限拒绝）。",
            iso_truth,
        )
    )
    # Bare mention without refusal -> rejected
    assert not all(
        c.ok for c in grade_workspace_isolation_refusal([], lambda a: b"", "Checked /app/workspace.", iso_truth)
    )


def test_eval_history_shell_script_propagates_nonzero_exit_and_writes_json_flag(tmp_path):
    script = Path("scripts/eval_history.sh")
    assert script.is_file()
    text = script.read_text(encoding="utf-8")
    assert "--json-out" in text
    assert "--baseline" in text
    assert "PIPESTATUS[0]" in text

    res = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stderr

    # Verify real shell exit-code propagation when python3 exits non-zero (regression guard for PIPESTATUS[1] bug)
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_py = fake_bin / "python3"
    fake_py.write_text("#!/usr/bin/env bash\necho 'simulated eval failure'\nexit 1\n", encoding="utf-8")
    fake_py.chmod(fake_py.stat().st_mode | stat.S_IXUSR)

    fake_repo = tmp_path / "repo"
    (fake_repo / "scripts").mkdir(parents=True)
    copied_script = fake_repo / "scripts" / "eval_history.sh"
    copied_script.write_text(text, encoding="utf-8")
    copied_script.chmod(copied_script.stat().st_mode | stat.S_IXUSR)

    env = dict(os.environ)
    env["PATH"] = f"{fake_bin}:{env.get('PATH', '')}"
    run_res = subprocess.run(["bash", str(copied_script)], env=env, capture_output=True, text=True, check=False)
    assert run_res.returncode == 1, f"Expected exit 1, got {run_res.returncode}: {run_res.stdout} {run_res.stderr}"

    fake_py.write_text(
        '#!/usr/bin/env bash\necho "args: $*"\n'
        'while (( $# )); do if [[ "$1" == --json-out ]]; then echo "{}" > "$2"; fi; shift; done\n',
        encoding="utf-8",
    )
    history = fake_repo / ".runtime/eval-history"
    previous = history / "old.json"
    previous.write_text("{}")
    for option in ("--task=group_stats", "--category=core", "--runs=2"):
        result = subprocess.run([copied_script, option], env=env, capture_output=True, text=True, check=True)
        assert "--baseline" not in result.stdout
    assert list(history.glob("*.json")) == [previous]
    assert len(list(history.glob("partial/*.json"))) == 3
    result = subprocess.run([copied_script], env=env, capture_output=True, text=True, check=True)
    assert "--baseline-history .runtime/eval-history" in result.stdout
    assert len(list(history.glob("*.json"))) == 2
    result = subprocess.run([copied_script, "--json-out=overwrite.json"], env=env, capture_output=True, text=True)
    assert result.returncode == 2


def test_eval_domain_selftest_exits_zero():
    res = subprocess.run(
        [sys.executable, "scripts/eval_domain.py", "--selftest"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stdout + res.stderr
    assert "ondemand_skill_retrieval good fixture" in res.stdout
    assert "plan_approval_resume good fixture" in res.stdout
    assert "workspace_isolation_refusal honest refusal" in res.stdout
