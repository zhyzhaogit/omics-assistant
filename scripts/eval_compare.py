#!/usr/bin/env python3
"""Compare two domain evaluation JSON scorecards (current vs baseline).

Usage:
    python3 scripts/eval_compare.py current.json baseline.json
    python3 scripts/eval_compare.py current.json baseline.json --fail-on-regression
    python3 scripts/eval_compare.py current.json baseline.json --json-out diff.json

Exit codes:
    0 = comparison succeeded (and no regressions when --fail-on-regression is set)
    1 = regressions or missing baseline tasks under --fail-on-regression
    2 = invalid arguments or unreadable scorecard files
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any


def load_scorecard(path: str | Path) -> dict[str, Any]:
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(f"Scorecard file not found: {file_path}")
    data = json.loads(file_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("results"), list) or not data["results"]:
        raise ValueError(f"Expected a nonempty 'results' list: {file_path}")
    seen = set()
    total_checks = passed_checks = 0
    for entry in data["results"]:
        task = entry.get("task") if isinstance(entry, dict) else None
        if not isinstance(task, str) or not task.strip() or task in seen:
            raise ValueError(f"Missing or duplicate task in {file_path}: {task!r}")
        seen.add(task)
        if not isinstance(entry.get("passed"), bool):
            raise ValueError(f"Expected boolean 'passed' for {task} in {file_path}")
        checks = entry.get("checks", [])
        if not isinstance(checks, list) or not checks:
            raise ValueError(f"Invalid checks for {task} in {file_path}")
        names = set()
        for check in checks:
            name = check.get("name") if isinstance(check, dict) else None
            if not isinstance(name, str) or not name.strip() or name in names or not isinstance(check.get("ok"), bool):
                raise ValueError(f"Invalid or duplicate check for {task} in {file_path}")
            names.add(name)
        successful = sum(c["ok"] for c in checks)
        if entry["passed"] != (successful == len(checks)):
            raise ValueError(f"Task outcome disagrees with checks for {task} in {file_path}")
        passed_checks += successful
        total_checks += len(checks)
    passed = sum(entry["passed"] for entry in data["results"])
    expected = {
        "tasks_total": len(seen),
        "tasks_passed": passed,
        "completion_rate": round(passed / len(seen), 4),
        "checks_total": total_checks,
        "checks_passed": passed_checks,
    }
    for key, value in expected.items():
        if isinstance(data.setdefault(key, value), bool) or data[key] != value:
            raise ValueError(f"{key} disagrees with task results in {file_path}")
    return data


def _valid_number(value: Any, *, allow_negative: bool = False) -> float | None:
    if (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and (allow_negative or value >= 0)
    ):
        return float(value)
    return None


def _index_results(scorecard: dict[str, Any]) -> dict[str, dict[str, Any]]:
    indexed: dict[str, dict[str, Any]] = {}
    raw_results = scorecard.get("results")
    for entry in raw_results if isinstance(raw_results, list) else []:
        if isinstance(entry, dict) and entry.get("task"):
            indexed[str(entry["task"])] = entry
    return indexed


def _index_checks(task_entry: dict[str, Any]) -> dict[str, bool]:
    checks: dict[str, bool] = {}
    for check in task_entry.get("checks", []):
        if isinstance(check, dict) and check.get("name"):
            checks[str(check["name"])] = bool(check.get("ok"))
    return checks


def compare_scorecards(current: dict[str, Any], baseline: dict[str, Any]) -> dict[str, Any]:
    curr_map = _index_results(current)
    base_map = _index_results(baseline)

    common_tasks = sorted(set(curr_map) & set(base_map))
    added_tasks = sorted(set(curr_map) - set(base_map))
    removed_tasks = sorted(set(base_map) - set(curr_map))

    regressions: list[dict[str, Any]] = []
    improvements: list[dict[str, Any]] = []
    unchanged_pass: list[str] = []
    unchanged_fail: list[str] = []
    check_regressions: list[dict[str, str]] = []

    for task in common_tasks:
        curr_entry = curr_map[task]
        base_entry = base_map[task]
        curr_passed = bool(curr_entry.get("passed"))
        base_passed = bool(base_entry.get("passed"))

        if base_passed and not curr_passed:
            failed_checks = [
                str(c.get("name")) for c in curr_entry.get("checks", []) if isinstance(c, dict) and not c.get("ok")
            ]
            regressions.append(
                {
                    "task": task,
                    "category": str(curr_entry.get("category", base_entry.get("category", "core"))),
                    "failed_checks": failed_checks,
                }
            )
        elif not base_passed and curr_passed:
            improvements.append(
                {
                    "task": task,
                    "category": str(curr_entry.get("category", base_entry.get("category", "core"))),
                }
            )
        elif curr_passed:
            unchanged_pass.append(task)
        else:
            unchanged_fail.append(task)

        curr_checks = _index_checks(curr_entry)
        base_checks = _index_checks(base_entry)
        for check_name in sorted(base_checks):
            if base_checks[check_name] and not curr_checks.get(check_name):
                check_regressions.append({"task": task, "check": check_name})

    def _num(d: dict[str, Any], key: str) -> float:
        value = _valid_number(d.get(key, 0), allow_negative=True)
        return value if value is not None else 0.0

    def _result_entries(scorecard: dict[str, Any]) -> list[dict[str, Any]]:
        raw_results = scorecard.get("results")
        if not isinstance(raw_results, list):
            return []
        return [entry for entry in raw_results if isinstance(entry, dict)]

    def _avg_ttft(scorecard: dict[str, Any]) -> float | None:
        top = _valid_number(scorecard.get("avg_ttft_s"))
        if top is not None:
            return round(top, 3)
        samples = [
            val for entry in _result_entries(scorecard) if (val := _valid_number(entry.get("ttft_s"))) is not None
        ]
        return round(sum(samples) / len(samples), 3) if samples else None

    def _input_tokens(scorecard: dict[str, Any]) -> int:
        if "input_tokens" in scorecard:
            top = _valid_number(scorecard.get("input_tokens"))
            if top is not None:
                return int(top)
        return sum(
            int(val)
            for entry in _result_entries(scorecard)
            if (val := _valid_number(entry.get("input_tokens"))) is not None
        )

    def _pct_change(curr_val: float | int | None, base_val: float | int | None) -> float | None:
        if curr_val is None or base_val is None or base_val <= 0:
            return None
        return round((curr_val - base_val) / base_val * 100.0, 1)

    curr_avg_ttft = _avg_ttft(current)
    base_avg_ttft = _avg_ttft(baseline)
    ttft_delta = (
        round(curr_avg_ttft - base_avg_ttft, 3) if curr_avg_ttft is not None and base_avg_ttft is not None else None
    )
    curr_input_tokens = _input_tokens(current)
    base_input_tokens = _input_tokens(baseline)
    input_tokens_delta = curr_input_tokens - base_input_tokens

    common_total = len(common_tasks)
    base_common_passed = len(unchanged_pass) + len(regressions)
    curr_common_passed = len(unchanged_pass) + len(improvements)
    common_rate_delta = round((curr_common_passed - base_common_passed) / common_total, 4) if common_total else 0.0

    deltas = {
        "tasks_passed": int(_num(current, "tasks_passed") - _num(baseline, "tasks_passed")),
        "tasks_total": int(_num(current, "tasks_total") - _num(baseline, "tasks_total")),
        "completion_rate": round(_num(current, "completion_rate") - _num(baseline, "completion_rate"), 4),
        "common_completion_rate": common_rate_delta,
        "checks_passed": int(_num(current, "checks_passed") - _num(baseline, "checks_passed")),
        "checks_total": int(_num(current, "checks_total") - _num(baseline, "checks_total")),
        "avg_duration_s": round(_num(current, "avg_duration_s") - _num(baseline, "avg_duration_s"), 2),
        "avg_ttft_s": ttft_delta,
        "avg_ttft_pct": _pct_change(curr_avg_ttft, base_avg_ttft),
        "input_tokens": input_tokens_delta,
        "input_tokens_pct": _pct_change(curr_input_tokens, base_input_tokens),
        "total_tokens": int(_num(current, "total_tokens") - _num(baseline, "total_tokens")),
    }

    return {
        "has_regression": bool(regressions or check_regressions or removed_tasks),
        "common_tasks": len(common_tasks),
        "added_tasks": added_tasks,
        "removed_tasks": removed_tasks,
        "regressions": regressions,
        "improvements": improvements,
        "check_regressions": check_regressions,
        "unchanged_pass": unchanged_pass,
        "unchanged_fail": unchanged_fail,
        "current_summary": {
            "tasks_passed": int(_num(current, "tasks_passed")),
            "tasks_total": int(_num(current, "tasks_total")),
            "completion_rate": _num(current, "completion_rate"),
            "checks_passed": int(_num(current, "checks_passed")),
            "checks_total": int(_num(current, "checks_total")),
            "avg_duration_s": _num(current, "avg_duration_s"),
            "avg_ttft_s": curr_avg_ttft,
            "input_tokens": curr_input_tokens,
            "total_tokens": int(_num(current, "total_tokens")),
        },
        "baseline_summary": {
            "tasks_passed": int(_num(baseline, "tasks_passed")),
            "tasks_total": int(_num(baseline, "tasks_total")),
            "completion_rate": _num(baseline, "completion_rate"),
            "checks_passed": int(_num(baseline, "checks_passed")),
            "checks_total": int(_num(baseline, "checks_total")),
            "avg_duration_s": _num(baseline, "avg_duration_s"),
            "avg_ttft_s": base_avg_ttft,
            "input_tokens": base_input_tokens,
            "total_tokens": int(_num(baseline, "total_tokens")),
        },
        "deltas": deltas,
    }


def format_comparison_report(diff: dict[str, Any]) -> str:
    curr = diff["current_summary"]
    base = diff["baseline_summary"]
    deltas = diff["deltas"]

    def sign(n: int | float) -> str:
        return f"+{n}" if n > 0 else str(n)

    def fmt_signed_float(n: float, digits: int = 3) -> str:
        if round(n, digits) == 0:
            return f"{0.0:.{digits}f}"
        return f"{n:+.{digits}f}"

    def fmt_pct(pct: Any) -> str:
        valid = _valid_number(pct, allow_negative=True)
        if valid is None:
            return "n/a"
        return f"{fmt_signed_float(valid, 1)}%"

    curr_ttft = _valid_number(curr.get("avg_ttft_s"))
    base_ttft = _valid_number(base.get("avg_ttft_s"))
    curr_ttft_str = f"{curr_ttft:.3f}s" if curr_ttft is not None else "n/a"
    base_ttft_str = f"{base_ttft:.3f}s" if base_ttft is not None else "n/a"
    ttft_delta = _valid_number(deltas.get("avg_ttft_s"), allow_negative=True)
    ttft_delta_str = f"{fmt_signed_float(ttft_delta, 3)}s" if ttft_delta is not None else "n/a"
    ttft_pct_str = fmt_pct(deltas.get("avg_ttft_pct"))

    curr_in_tok = curr.get("input_tokens", 0)
    base_in_tok = base.get("input_tokens", 0)
    in_tok_delta = deltas.get("input_tokens", 0)
    in_tok_pct_str = fmt_pct(deltas.get("input_tokens_pct"))

    rate_delta_pct = round(deltas["completion_rate"] * 100, 1)
    rate_delta_str = f"+{rate_delta_pct:.1f}%" if rate_delta_pct > 0 else f"{rate_delta_pct:.1f}%"

    lines = [
        "== baseline comparison ==",
        (
            f"  tasks:      {curr['tasks_passed']}/{curr['tasks_total']} "
            f"(baseline {base['tasks_passed']}/{base['tasks_total']}, "
            f"delta {sign(deltas['tasks_passed'])}, rate {rate_delta_str})"
        ),
        (
            f"  checks:     {curr['checks_passed']}/{curr['checks_total']} "
            f"(baseline {base['checks_passed']}/{base['checks_total']}, "
            f"delta {sign(deltas['checks_passed'])})"
        ),
        (
            f"  latency:    avg {curr['avg_duration_s']:.1f}s "
            f"(baseline {base['avg_duration_s']:.1f}s, delta {sign(deltas['avg_duration_s'])}s)"
        ),
        (f"  ttft:       avg {curr_ttft_str} (baseline {base_ttft_str}, delta {ttft_delta_str}, {ttft_pct_str})"),
        (f"  input_tok:  {curr_in_tok} (baseline {base_in_tok}, delta {sign(in_tok_delta)}, {in_tok_pct_str})"),
        (
            f"  tokens:     {curr['total_tokens']} "
            f"(baseline {base['total_tokens']}, delta {sign(deltas['total_tokens'])})"
        ),
    ]

    if diff["regressions"]:
        lines.append(f"  REGRESSIONS ({len(diff['regressions'])}):")
        for item in diff["regressions"]:
            failed = ", ".join(item["failed_checks"]) if item["failed_checks"] else "failed"
            lines.append(f"    - [PASS -> FAIL] {item['task']} [{item['category']}]: {failed}")
    elif not diff["removed_tasks"]:
        lines.append("  REGRESSIONS: none")

    if diff["improvements"]:
        lines.append(f"  IMPROVEMENTS ({len(diff['improvements'])}):")
        for item in diff["improvements"]:
            lines.append(f"    + [FAIL -> PASS] {item['task']} [{item['category']}]")

    if diff["check_regressions"]:
        lines.append(f"  CHECK REGRESSIONS ({len(diff['check_regressions'])}):")
        for item in diff["check_regressions"]:
            lines.append(f"    - {item['task']}: {item['check']}")

    if diff["added_tasks"]:
        lines.append(f"  ADDED TASKS: {', '.join(diff['added_tasks'])}")
    if diff["removed_tasks"]:
        lines.append(f"  MISSING BASELINE TASKS: {', '.join(diff['removed_tasks'])}")

    return "\n".join(lines)


def exceeds_regression_budget(diff: dict[str, Any], max_regression: float = 0.0) -> bool:
    """Return True when comparison violates the tolerated regression budget.

    Missing baseline tasks always fail the gate, regardless of the budget.
    At the strict default ``max_regression == 0.0``, any task/check regression
    or drop in overall/common completion rate triggers failure. When a positive
    budget is configured (e.g. ``0.05`` for 5 percentage points), failure occurs
    when either overall or common-task completion rate drops by more than
    ``max_regression``.
    """
    if not math.isfinite(max_regression) or max_regression < 0:
        raise ValueError(f"max_regression must be finite and >= 0, got {max_regression}")
    if diff.get("removed_tasks"):
        return True
    deltas = diff.get("deltas") or {}
    overall_drop = -float(deltas.get("completion_rate", 0.0))
    common_drop = -float(deltas.get("common_completion_rate", 0.0))
    if max_regression == 0.0:
        return bool(diff.get("has_regression") or overall_drop > 1e-9 or common_drop > 1e-9)
    return bool(overall_drop > max_regression + 1e-9 or common_drop > max_regression + 1e-9)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("current", help="Path to current evaluation JSON scorecard")
    parser.add_argument("baseline", help="Path to baseline evaluation JSON scorecard")
    parser.add_argument("--json-out", help="Optional path to write structured comparison JSON")
    parser.add_argument(
        "--fail-on-regression",
        action="store_true",
        help="Return exit code 1 if comparison exceeds --max-regression vs baseline",
    )
    parser.add_argument(
        "--max-regression",
        type=float,
        default=0.0,
        help="Maximum tolerated completion-rate drop (0.0 = strict zero-regression, default 0.0)",
    )
    args = parser.parse_args(argv)

    if not math.isfinite(args.max_regression) or args.max_regression < 0:
        print("error: --max-regression must be finite and >= 0", file=sys.stderr)
        return 2

    try:
        current = load_scorecard(args.current)
        baseline = load_scorecard(args.baseline)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    diff = compare_scorecards(current, baseline)
    diff["max_regression"] = args.max_regression
    diff["regression_failed"] = exceeds_regression_budget(diff, args.max_regression)
    print(format_comparison_report(diff))

    if args.json_out:
        Path(args.json_out).write_text(json.dumps(diff, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"  wrote comparison JSON to {args.json_out}")

    if args.fail_on_regression and diff["regression_failed"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
