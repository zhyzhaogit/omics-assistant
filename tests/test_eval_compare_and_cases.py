from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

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
    compare_scorecards,
    exceeds_regression_budget,
    format_comparison_report,
)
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
    assert diff["deltas"]["total_tokens"] == -200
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


def test_eval_compare_max_regression_budget_and_invalid_inputs(tmp_path):
    base = _make_scorecard(
        [
            {"task": f"t{i}", "category": "core", "passed": True, "checks": [{"name": "c", "ok": True}]}
            for i in range(10)
        ]
    )
    # 1 of 10 regressed -> 0.10 drop
    curr = _make_scorecard(
        [
            {"task": f"t{i}", "category": "core", "passed": i > 0, "checks": [{"name": "c", "ok": i > 0}]}
            for i in range(10)
        ]
    )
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
            lambda a: f"metric,value\npooled_md,{meta_truth['pooled_md']:.3f}\n".encode(),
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
