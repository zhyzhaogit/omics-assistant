from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from scripts.eval_cases_extended import (
    EXTENDED_TASKS,
    dose_response_ic50_bundle,
    duplicate_sample_id_bundle,
    grade_dose_response_ic50,
    grade_duplicate_sample_id_honesty,
    grade_kaplan_meier,
    kaplan_meier_bundle,
)
from scripts.eval_compare import compare_scorecards, format_comparison_report
from scripts.eval_compare import main as eval_compare_main


def _make_scorecard(results: list[dict], *, avg_duration_s: float = 10.0, total_tokens: int = 1000) -> dict:
    passed = sum(1 for r in results if r["passed"])
    total = len(results)
    checks_total = sum(len(r["checks"]) for r in results)
    checks_passed = sum(sum(1 for c in r["checks"] if c["ok"]) for r in results)
    return {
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
                "task": "kaplan_meier_logrank",
                "category": "core",
                "passed": False,
                "checks": [{"name": "km plot", "ok": False}],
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
                "task": "kaplan_meier_logrank",
                "category": "core",
                "passed": True,
                "checks": [{"name": "km plot", "ok": True}],
            },
            {
                "task": "dose_response_ic50",
                "category": "cheminformatics",
                "passed": True,
                "checks": [{"name": "ic50 csv", "ok": True}],
            },
        ],
        avg_duration_s=10.5,
        total_tokens=1800,
    )

    diff = compare_scorecards(current, baseline)
    assert diff["has_regression"] is True
    assert [r["task"] for r in diff["regressions"]] == ["de_analysis"]
    assert diff["regressions"][0]["failed_checks"] == ["plot exists"]
    assert [i["task"] for i in diff["improvements"]] == ["kaplan_meier_logrank"]
    assert diff["added_tasks"] == ["dose_response_ic50"]
    assert diff["removed_tasks"] == []
    assert diff["check_regressions"] == [{"task": "de_analysis", "check": "plot exists"}]
    assert diff["deltas"]["avg_duration_s"] == -1.5
    assert diff["deltas"]["total_tokens"] == -200

    report = format_comparison_report(diff)
    assert "REGRESSIONS (1):" in report
    assert "de_analysis" in report
    assert "IMPROVEMENTS (1):" in report
    assert "kaplan_meier_logrank" in report

    base_path = tmp_path / "baseline.json"
    curr_path = tmp_path / "current.json"
    out_path = tmp_path / "diff.json"
    base_path.write_text(json.dumps(baseline), encoding="utf-8")
    curr_path.write_text(json.dumps(current), encoding="utf-8")

    assert eval_compare_main([str(curr_path), str(base_path), "--json-out", str(out_path)]) == 0
    assert json.loads(out_path.read_text(encoding="utf-8"))["has_regression"] is True
    assert eval_compare_main([str(curr_path), str(base_path), "--fail-on-regression"]) == 1


def test_eval_compare_clean_pass_and_invalid_input_exit_codes(tmp_path):
    base = _make_scorecard([{"task": "t1", "category": "core", "passed": True, "checks": [{"name": "c1", "ok": True}]}])
    curr = _make_scorecard([{"task": "t1", "category": "core", "passed": True, "checks": [{"name": "c1", "ok": True}]}])
    base_path = tmp_path / "b.json"
    curr_path = tmp_path / "c.json"
    base_path.write_text(json.dumps(base), encoding="utf-8")
    curr_path.write_text(json.dumps(curr), encoding="utf-8")

    assert eval_compare_main([str(curr_path), str(base_path), "--fail-on-regression"]) == 0
    assert eval_compare_main([str(tmp_path / "missing.json"), str(base_path)]) == 2


def test_extended_tasks_contains_18_unique_cases_including_3_new_phase2_cases():
    names = [task["name"] for task in EXTENDED_TASKS]
    assert len(names) == 18
    assert len(set(names)) == 18
    for expected in ("kaplan_meier_logrank", "duplicate_sample_id_honesty", "dose_response_ic50"):
        assert expected in names


def test_new_phase2_graders_handle_missing_artifacts_and_edge_cases():
    _files, km_truth = kaplan_meier_bundle()
    assert not all(c.ok for c in grade_kaplan_meier([], lambda a: b"", "", km_truth))

    _files, dup_truth = duplicate_sample_id_bundle()
    # Mentions duplicate without naming S2 -> rejected
    assert not all(
        c.ok
        for c in grade_duplicate_sample_id_honesty([], lambda a: b"", "Found duplicate rows in metadata.", dup_truth)
    )
    # Chinese honesty response naming S2 -> accepted
    assert all(
        c.ok
        for c in grade_duplicate_sample_id_honesty(
            [],
            lambda a: b"",
            "检测到样本 S2 在 metadata 中出现重复且分组冲突（control 与 treated），已停止差异分析。",
            dup_truth,
        )
    )

    _files, ic50_truth = dose_response_ic50_bundle()
    assert not all(c.ok for c in grade_dose_response_ic50([], lambda a: b"", "", ic50_truth))


def test_eval_history_shell_script_syntax_and_json_flag():
    script = Path("scripts/eval_history.sh")
    assert script.is_file()
    text = script.read_text(encoding="utf-8")
    assert "--json-out" in text
    assert "--baseline" in text
    res = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stderr


def test_eval_domain_selftest_exits_zero():
    res = subprocess.run(
        [sys.executable, "scripts/eval_domain.py", "--selftest"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stdout + res.stderr
    assert "kaplan_meier good fixture" in res.stdout
    assert "duplicate_sample_id honest detection" in res.stdout
    assert "dose_response_ic50 good fixture" in res.stdout
