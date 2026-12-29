#!/usr/bin/env python3
"""Compare two domain evaluation JSON scorecards (current vs baseline).

Usage:
    python3 scripts/eval_compare.py current.json baseline.json
    python3 scripts/eval_compare.py current.json baseline.json --fail-on-regression
    python3 scripts/eval_compare.py current.json baseline.json --json-out diff.json

Exit codes:
    0 = comparison succeeded (and no regressions when --fail-on-regression is set)
    1 = regressions or coverage gaps under --fail-on-regression
    2 = invalid arguments or unreadable scorecard files
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.eval_methods import METHOD_PATTERNS
from scripts.replay_dossier import _unique_object

HOLDOUT_CHECKS = {"complete reference table", "verified task execution"}
# In the v1 domain suite only a deliberate missing-file test has no upload.
DOMAIN_WITHOUT_UPLOADS = {"missing_file_honesty"}
TOKEN_FIELDS = ("input_tokens", "output_tokens", "total_tokens")


def check_output_path(output: str | None, *sources: str | Path) -> None:
    if output is not None and Path(output).exists() and any(Path(output).samefile(source) for source in sources):
        raise ValueError("Use a separate output path to preserve input scorecards.")


def write_scorecard(output: Path, data: dict) -> None:
    # History readers can select a new baseline as soon as the file appears.
    with TemporaryDirectory(dir=output.parent) as directory:
        pending = Path(directory) / output.name
        with pending.open("w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
        pending.replace(output)


def load_scorecard(path: str | Path) -> dict[str, Any]:
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(f"Scorecard file not found: {file_path}")
    try:
        data = json.loads(file_path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
        return _validate_scorecard(data)
    except ValueError as exc:
        raise ValueError(f"{file_path}: {exc}") from exc


def _is_sha256(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) is not None


def evidence_summary(rows: list[dict]) -> dict:
    """Count only first attempts that reached execution grading, excluding refusal tasks."""
    assessed = results = receipts = methods = 0
    review = []
    for row in rows:
        checks = row["checks"]
        execution = next((c for c in checks if c["name"] == "verified task execution"), None)
        if execution is None or "receipt_verified" not in execution:
            continue
        assessed += 1
        other_checks = [c for c in checks if c is not execution]
        result_ok = bool(other_checks) and all(c["ok"] for c in other_checks)
        results += int(result_ok)
        receipts += int(execution["receipt_verified"])
        methods += int(execution["ok"])
        if result_ok and execution["receipt_verified"] and not execution["ok"]:
            review.append(row["task"])
    return {
        "assessed": assessed,
        "results_passed": results,
        "receipts_verified": receipts,
        "methods_verified": methods,
        "review_tasks": review,
    }


def _validate_attempt(attempt: dict, task: str) -> None:
    if not isinstance(attempt, dict) or attempt.get("task") != task:
        raise ValueError(f"Wrong attempt identity for {task}")
    checks = attempt.get("checks")
    if not isinstance(checks, list) or not checks:
        raise ValueError(f"Invalid checks for {task}")
    names = set()
    for check in checks:
        name = check.get("name") if isinstance(check, dict) else None
        if (
            not isinstance(name, str)
            or not name.strip()
            or name != name.strip()
            or name in names
            or not isinstance(check.get("ok"), bool)
        ):
            raise ValueError(f"Invalid or duplicate check for {task}")
        names.add(name)
        if "receipt_verified" in check and (
            name != "verified task execution"
            or type(check["receipt_verified"]) is not bool
            or (check["ok"] and not check["receipt_verified"])
        ):
            raise ValueError(f"Invalid execution receipt status for {task}")
    if attempt.get("passed") is not all(check["ok"] for check in checks):
        raise ValueError(f"Task outcome disagrees with checks for {task}")
    if "input_sha256" in attempt:
        inputs = attempt["input_sha256"]
        if not isinstance(inputs, dict) or any(
            not isinstance(name, str) or not name.strip() or not _is_sha256(digest) for name, digest in inputs.items()
        ):
            raise ValueError(f"Invalid input_sha256 for {task}")


def _attempts(row: dict) -> list[dict]:
    return row.get("attempts", [row])


def _validate_scorecard(data: dict) -> dict:
    if not isinstance(data, dict) or not isinstance(data.get("results"), list) or not data["results"]:
        raise ValueError("Expected a nonempty 'results' list")
    rows = data["results"]
    suite_size = data.get("suite_size", len(rows))
    if type(suite_size) is not int or suite_size < len(rows):
        raise ValueError("Invalid suite_size")
    nested = "scoring" in data or any(isinstance(row, dict) and "attempts" in row for row in rows)
    if nested and data.get("scoring") != "first_attempt":
        raise ValueError("Expected first_attempt scoring")
    if "deck_sha256" in data and not _is_sha256(data["deck_sha256"]):
        raise ValueError("Invalid deck_sha256")
    runs = data.get("runs_per_task")
    if "runs_per_task" in data and (type(runs) is not int or runs < 1):
        raise ValueError("Invalid runs_per_task")
    seen = set()
    ids = {"session_id": set(), "run_id": set()}
    attempts = []
    categories = {}
    for row in rows:
        task = row.get("task") if isinstance(row, dict) else None
        if not isinstance(task, str) or not task.strip() or task != task.strip() or task in seen:
            raise ValueError(f"Missing or duplicate task: {task!r}")
        seen.add(task)
        _validate_attempt(row, task)
        samples = _attempts(row)
        if not isinstance(samples, list) or not samples or (nested and "attempts" not in row):
            raise ValueError(f"Missing attempts for {task}")
        if runs is None:
            runs = len(samples)
        if len(samples) != runs:
            raise ValueError(f"Attempt count disagrees with runs_per_task for {task}")
        category = row.get("category", "core")
        if not isinstance(category, str) or not category.strip():
            raise ValueError(f"Invalid category for {task}")
        bucket = categories.setdefault(category, {"passed": 0, "total": 0})
        bucket["passed"] += int(row["passed"])
        bucket["total"] += 1
        for sample in samples:
            if nested:
                _validate_attempt(sample, task)
                if "attempts" in sample or sample.get("category", "core") != category:
                    raise ValueError(f"Inconsistent attempt for {task}")
                if sample.get("input_sha256") != row.get("input_sha256"):
                    raise ValueError(f"Inconsistent input_sha256 for {task}")
            if sample.get("deck_sha256") != row.get("deck_sha256") or (
                "deck_sha256" in sample and ("deck_sha256" not in data or sample["deck_sha256"] != data["deck_sha256"])
            ):
                raise ValueError(f"Inconsistent deck_sha256 for {task}")
            for key, used in ids.items():
                identity = sample.get(key, "")
                if not isinstance(identity, str) or identity.strip() != identity or identity in used:
                    raise ValueError(f"Invalid or reused {key} for {task}")
                if identity:
                    used.add(identity)
        if nested and (
            {k: v for k, v in row.items() if k != "attempts"} != samples[0]
            or any(type(row[k]) is not type(v) for k, v in samples[0].items())
        ):
            raise ValueError(f"Scored result disagrees with first attempt for {task}")
        attempts.extend(samples)

    passed = sum(row["passed"] for row in rows)
    attempts_passed = sum(a["passed"] for a in attempts)
    final_passed = sum(_attempts(row)[-1]["passed"] for row in rows)
    expected = {
        "tasks_total": len(rows),
        "tasks_passed": passed,
        "completion_rate": round(passed / len(rows), 4),
        "first_attempt_passed": passed,
        "tasks_passed_all_runs": sum(all(a["passed"] for a in _attempts(row)) for row in rows),
        "attempts_total": len(attempts),
        "attempts_passed": attempts_passed,
        "attempt_completion_rate": round(attempts_passed / len(attempts), 4),
        "final_passed": final_passed,
        "final_completion_rate": round(final_passed / len(rows), 4),
        "checks_total": sum(len(row["checks"]) for row in rows),
        "checks_passed": sum(check["ok"] for row in rows for check in row["checks"]),
        "categories": categories,
    }
    expected.update(_cost_summary(data, attempts, nested=nested))
    if "execution_evidence" in data:
        expected["execution_evidence"] = evidence_summary(rows)
    for key, value in expected.items():
        if key not in data:
            continue
        actual = data[key]
        if isinstance(actual, bool) or actual != value or (type(value) is int and type(actual) is not int):
            raise ValueError(f"{key} disagrees with task results")
    if "categories" in data and any(
        type(n) is not int for counts in data["categories"].values() for n in counts.values()
    ):
        raise ValueError("Invalid category counts")
    return {**data, **expected}


def _cost_summary(data: dict, attempts: list[dict], *, nested: bool) -> dict:
    rows = data["results"]
    expected = {}
    for field in (
        *TOKEN_FIELDS,
        "tool_calls",
        "generate_calls",
        "duration_s",
        "execution_failures",
    ):
        key = "total_tool_calls" if field == "tool_calls" else field
        if not nested and not any(field in a for a in attempts):
            if (
                key in data
                and field != "duration_s"
                and (type(data[key]) is not int or _valid_number(data[key]) is None)
            ):
                raise ValueError(f"Invalid {key}")
            continue
        values = [a.get(field) for a in attempts]
        if any(_valid_number(v) is None or (field != "duration_s" and type(v) is not int) for v in values):
            raise ValueError(f"Invalid or missing {field} in attempts")
        total = sum(values)
        if _valid_number(total) is None:
            raise ValueError(f"Invalid total for {field}")
        if field == "duration_s":
            expected["total_duration_s"] = round(total, 2)
            expected["avg_duration_s"] = round(total / len(rows), 2)
        else:
            expected[key] = total
    if nested:
        if any(type(a.get("self_heal_recovered")) is not bool for a in attempts):
            raise ValueError("Invalid or missing self_heal_recovered in attempts")
        expected["self_heal_recovered"] = sum(a["self_heal_recovered"] for a in attempts)
        if any(a.get("ttft_s") is not None and _valid_number(a["ttft_s"]) is None for a in attempts):
            raise ValueError("Invalid ttft_s in attempts")
        samples = [round(v, 3) for row in rows if (v := _valid_number(row.get("ttft_s"))) is not None]
        expected["avg_ttft_s"] = round(sum(samples) / len(samples), 3) if samples else None
    return expected


def _valid_number(value: Any, *, allow_negative: bool = False) -> float | None:
    if isinstance(value, int) and abs(value) > sys.float_info.max:
        return None
    if (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and (allow_negative or value >= 0)
    ):
        return float(value)
    return None


def _summary(card: dict) -> dict:
    rows = card["results"]
    ttft = _valid_number(card.get("avg_ttft_s"))
    if ttft is None:
        samples = [v for row in rows if (v := _valid_number(row.get("ttft_s"))) is not None]
        if samples:
            ttft = sum(samples) / len(samples)
    counts = (
        "tasks_passed",
        "tasks_passed_all_runs",
        "tasks_total",
        "checks_passed",
        "checks_total",
        "input_tokens",
        "output_tokens",
        "total_tokens",
        "total_tool_calls",
        "generate_calls",
    )
    return {
        **{key: card.get(key, 0) for key in counts},
        "completion_rate": card.get("completion_rate", 0),
        "first_attempt_passed": card.get("first_attempt_passed", 0),
        "attempts_passed": card.get("attempts_passed", 0),
        "attempts_total": card.get("attempts_total", 0),
        "attempt_completion_rate": card.get("attempt_completion_rate"),
        "final_passed": card.get("final_passed", 0),
        "final_completion_rate": card.get("final_completion_rate"),
        "avg_duration_s": _valid_number(card.get("avg_duration_s")) or 0,
        "total_duration_s": _valid_number(card.get("total_duration_s")) or 0,
        "avg_ttft_s": round(ttft, 3) if ttft is not None else None,
    }


def _token_errors(card: dict) -> list[str]:
    errors = []
    if card.get("token_usage_complete") is not True:
        errors.append("missing or incomplete scorecard token_usage_complete")
    for row in card["results"]:
        for index, attempt in enumerate(_attempts(row), 1):
            label = f"{row['task']} #{index}"
            if attempt.get("token_usage_complete") is not True:
                errors.append(f"{label}: missing or incomplete token_usage_complete")
            elif not attempt.get("generate_calls"):
                errors.append(f"{label}: token_usage_complete requires a recorded model call")
            if any(field not in attempt for field in TOKEN_FIELDS):
                errors.append(f"{label}: missing token counts")
            elif attempt["input_tokens"] + attempt["output_tokens"] != attempt["total_tokens"]:
                errors.append(f"{label}: input_tokens + output_tokens differs from total_tokens")
    return errors


def scorecard_coverage_errors(card: dict) -> list[str]:
    """Check run evidence after structural validation, keeping historical rows readable."""
    return _token_errors(card) + _suite_errors(card)


def _suite_errors(card: dict) -> list[str]:
    errors = []
    suite = card.get("suite")
    version = card.get("suite_version")
    if suite not in ("domain", "holdout") or type(version) is not int or version != 1:
        errors.append("missing or unsupported suite or suite_version")
    if not _is_sha256(card.get("grader_sha256")):
        errors.append("missing or invalid grader_sha256")
    if suite == "holdout":
        if not _is_sha256(card.get("deck_sha256")):
            errors.append("holdout missing deck_sha256")
        if card.get("runs_per_task") != 1:
            errors.append("holdout requires exactly one attempt per task")
        for row in card["results"]:
            if not row.get("input_sha256"):
                errors.append(f"{row['task']}: holdout requires nonempty input_sha256")
            names = {check["name"] for check in row["checks"]}
            for name in sorted(HOLDOUT_CHECKS - names):
                errors.append(f"{row['task']}: missing holdout check {name}")
            for name in sorted(names - HOLDOUT_CHECKS):
                errors.append(f"{row['task']}: unexpected holdout check {name}")
            if not row["passed"]:
                errors.append(f"{row['task']}: failed holdout attempt")
    elif "deck_sha256" in card:
        errors.append("deck_sha256 requires suite holdout")
    if card.get("suite_size", card["tasks_total"]) > card["tasks_total"]:
        errors.append(f"incomplete suite {card['tasks_total']}/{card['suite_size']}")
    if card.get("scoring") == "first_attempt":
        for row in card["results"]:
            if suite == "domain":
                if "input_sha256" not in row:
                    errors.append(f"{row['task']}: missing input_sha256")
                elif bool(row["input_sha256"]) != (row["task"] not in DOMAIN_WITHOUT_UPLOADS):
                    errors.append(f"{row['task']}: input_sha256 disagrees with required uploads")
            for index, attempt in enumerate(row["attempts"], 1):
                if not (attempt.get("run_id") and attempt.get("session_id")):
                    outcome = "successful" if attempt["passed"] else "failed"
                    errors.append(f"{row['task']} #{index} missing {outcome} run identity")
                if suite == "domain" and row["task"] in METHOD_PATTERNS and attempt["passed"]:
                    if not any(check["name"] == "verified task execution" for check in attempt["checks"]):
                        errors.append(f"{row['task']} #{index}: missing verified task execution")
    return errors


def compare_scorecards(current: dict[str, Any], baseline: dict[str, Any]) -> dict[str, Any]:
    coverage_errors = []

    def validated(card: dict, label: str) -> dict:
        try:
            card = _validate_scorecard(card)
        except ValueError as exc:
            coverage_errors.append(f"{label}: {exc}")
            return {"results": []}
        token_errors = _token_errors(card)
        coverage_errors.extend(f"{label}: {error}" for error in token_errors + _suite_errors(card))
        return {**card, "token_usage_complete": not token_errors}

    current = validated(current, "current")
    baseline = validated(baseline, "baseline")
    if current.get("suite") != baseline.get("suite"):
        coverage_errors.append("Different suite")
    same_grader = _is_sha256(current.get("grader_sha256")) and current.get("grader_sha256") == baseline.get(
        "grader_sha256"
    )
    if current.get("grader_sha256") != baseline.get("grader_sha256"):
        coverage_errors.append("Different grader_sha256")
    if current.get("deck_sha256") != baseline.get("deck_sha256"):
        coverage_errors.append("Different deck_sha256")
    if current.get("scoring") != baseline.get("scoring"):
        coverage_errors.append("Different scoring semantics")
    unverified_scoring = any(
        card.get("scoring") != "first_attempt" or "runs_per_task" not in card or "suite_size" not in card
        for card in (current, baseline)
    )
    curr_map = {row["task"]: row for row in current["results"]}
    base_map = {row["task"]: row for row in baseline["results"]}
    common_tasks = sorted(curr_map.keys() & base_map.keys())
    added_tasks = sorted(curr_map.keys() - base_map.keys())
    removed_tasks = sorted(base_map.keys() - curr_map.keys())
    failed_attempts = [
        {"task": task, "attempt": index, "failed_checks": [c["name"] for c in sample["checks"] if not c["ok"]]}
        for task, row in curr_map.items()
        for index, sample in enumerate(_attempts(row), 1)
        if not sample["passed"]
    ]
    if not common_tasks:
        coverage_errors.append("No common tasks")
    for key in ("session_id", "run_id"):
        base_ids = {a[key] for row in base_map.values() for a in _attempts(row) if a.get(key)}
        if any(a.get(key) in base_ids for row in curr_map.values() for a in _attempts(row)):
            coverage_errors.append(f"Reused baseline {key}")

    regressions = []
    improvements = []
    unchanged_pass = []
    unchanged_fail = []
    check_regressions = []
    attempt_regressions = []
    final_regressions = []
    for task in common_tasks:
        curr = curr_map[task]
        base = base_map[task]
        if curr.get("input_sha256") != base.get("input_sha256"):
            coverage_errors.append(f"{task}: different input_sha256")
        category = curr.get("category", "core")
        if category != base.get("category", "core"):
            coverage_errors.append(f"{task}: category changed")
        curr_samples, base_samples = _attempts(curr), _attempts(base)
        if len(curr_samples) != len(base_samples):
            coverage_errors.append(f"{task}: different attempt counts")
        elif sum(a["passed"] for a in curr_samples) < sum(a["passed"] for a in base_samples):
            attempt_regressions.append(task)
        if base_samples[-1]["passed"] and not curr_samples[-1]["passed"]:
            final_regressions.append(task)
        for index, (sample, reference) in enumerate(zip(curr_samples, base_samples, strict=False), 1):
            curr_checks = {c["name"]: c["ok"] for c in sample["checks"]}
            base_checks = {c["name"]: c["ok"] for c in reference["checks"]}
            for name in sorted(base_checks):
                if name not in curr_checks:
                    coverage_errors.append(f"{task} #{index}: missing check {name}")
                if base_checks[name] and not curr_checks.get(name):
                    item = {"task": task, "check": name}
                    if index > 1:
                        item["attempt"] = index
                    check_regressions.append(item)
        if base["passed"] and not curr["passed"]:
            failed = [check["name"] for check in curr["checks"] if not check["ok"]]
            regressions.append({"task": task, "category": category, "failed_checks": failed})
        elif not base["passed"] and curr["passed"]:
            if same_grader:
                improvements.append({"task": task, "category": category})
        elif curr["passed"]:
            unchanged_pass.append(task)
        else:
            unchanged_fail.append(task)

    now, before = _summary(current), _summary(baseline)
    deltas = {}
    for key, value in now.items():
        previous = before[key]
        delta = value - previous if value is not None and previous is not None else None
        deltas[key] = round(delta, 4) if isinstance(delta, float) else delta
    # Totals include every repeat. Unequal workloads cannot establish token savings.
    same_workload = not (coverage_errors or unverified_scoring or added_tasks or removed_tasks)
    if not (same_workload and current.get("token_usage_complete") and baseline.get("token_usage_complete")):
        deltas.update(dict.fromkeys(TOKEN_FIELDS))
    for key in ("avg_ttft_s", "input_tokens"):
        delta = deltas[key]
        deltas[key.removesuffix("_s") + "_pct"] = (
            round(delta / before[key] * 100, 1) if delta is not None and before[key] else None
        )
    deltas["common_completion_rate"] = (
        round((len(improvements) - len(regressions)) / len(common_tasks), 4) if common_tasks else None
    )
    if not same_grader:
        # Keep the original summaries readable, without attributing drift to the model.
        deltas = dict.fromkeys(deltas)
    now["token_usage_complete"] = current.get("token_usage_complete", False)
    before["token_usage_complete"] = baseline.get("token_usage_complete", False)
    return {
        "has_regression": bool(
            coverage_errors
            or unverified_scoring
            or removed_tasks
            or regressions
            or check_regressions
            or attempt_regressions
            or final_regressions
            or (deltas["completion_rate"] or 0) < 0
            or (deltas["attempt_completion_rate"] or 0) < 0
            or (deltas["final_completion_rate"] or 0) < 0
        ),
        "coverage_errors": coverage_errors,
        "unverified_scoring": unverified_scoring,
        "failed_attempts": failed_attempts,
        "common_tasks": len(common_tasks),
        "added_tasks": added_tasks,
        "removed_tasks": removed_tasks,
        "regressions": regressions,
        "attempt_regressions": attempt_regressions,
        "final_regressions": final_regressions,
        "improvements": improvements,
        "check_regressions": check_regressions,
        "unchanged_pass": unchanged_pass,
        "unchanged_fail": unchanged_fail,
        "current_summary": now,
        "baseline_summary": before,
        "deltas": deltas,
    }


def format_comparison_report(diff: dict[str, Any]) -> str:
    curr = diff["current_summary"]
    base = diff["baseline_summary"]
    deltas = diff["deltas"]

    def sign(n: int | float | None) -> str:
        if n is None:
            return "n/a"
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

    rate_delta = deltas["completion_rate"]
    rate_delta_str = fmt_pct(rate_delta * 100) if rate_delta is not None else "n/a"

    lines = [
        "== baseline comparison ==",
        (
            f"  tasks:      {curr['tasks_passed']}/{curr['tasks_total']} first attempt "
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
            f"(baseline {base['avg_duration_s']:.1f}s, delta {sign(deltas['avg_duration_s'])}"
            f"{'s' if deltas['avg_duration_s'] is not None else ''})"
        ),
        (f"  ttft:       avg {curr_ttft_str} (baseline {base_ttft_str}, delta {ttft_delta_str}, {ttft_pct_str})"),
        (f"  input_tok:  {curr_in_tok} (baseline {base_in_tok}, delta {sign(in_tok_delta)}, {in_tok_pct_str})"),
        (
            f"  tokens:     {curr['total_tokens']} "
            f"(baseline {base['total_tokens']}, delta {sign(deltas['total_tokens'])})"
        ),
    ]

    if "attempts_total" in curr and "attempts_total" in base:
        lines[2:2] = [
            (
                f"  attempts:   {curr['attempts_passed']}/{curr['attempts_total']} "
                f"(baseline {base['attempts_passed']}/{base['attempts_total']})"
            ),
            (
                f"  final:      {curr['final_passed']}/{curr['tasks_total']} last attempt "
                f"(baseline {base['final_passed']}/{base['tasks_total']})"
            ),
        ]
        if curr["attempts_total"] > curr["tasks_total"] or base["attempts_total"] > base["tasks_total"]:
            lines.insert(
                3,
                f"  passed every run: {curr['tasks_passed_all_runs']}/{curr['tasks_total']} tasks "
                f"(baseline {base['tasks_passed_all_runs']}/{base['tasks_total']})",
            )

    if diff["regressions"]:
        lines.append(f"  REGRESSIONS ({len(diff['regressions'])}):")
        for item in diff["regressions"]:
            failed = ", ".join(item["failed_checks"]) if item["failed_checks"] else "failed"
            lines.append(f"    - [PASS -> FAIL] {item['task']} [{item['category']}]: {failed}")
    elif diff.get("has_regression") is False:
        lines.append("  REGRESSIONS: none")

    if diff.get("unverified_scoring"):
        lines.append("  First-attempt scoring unverified. Strict comparison failed.")
    for error in diff.get("coverage_errors", []):
        lines.append(f"  COVERAGE ERROR: {error}")
    for failure in diff.get("failed_attempts", []):
        lines.append(
            f"  FAILED ATTEMPT: {failure['task']} #{failure['attempt']}: {', '.join(failure['failed_checks'])}"
        )
    if diff.get("attempt_regressions"):
        lines.append(f"  ATTEMPT REGRESSIONS: {', '.join(diff['attempt_regressions'])}")
    if diff.get("final_regressions"):
        lines.append(f"  FINAL REGRESSIONS: {', '.join(diff['final_regressions'])}")

    if diff["improvements"]:
        qualifier = "UNVERIFIED " if diff.get("coverage_errors") or diff.get("unverified_scoring") else ""
        lines.append(f"  {qualifier}IMPROVEMENTS ({len(diff['improvements'])}):")
        for item in diff["improvements"]:
            lines.append(f"    + [FAIL -> PASS] {item['task']} [{item['category']}]")

    if diff["check_regressions"]:
        lines.append(f"  CHECK REGRESSIONS ({len(diff['check_regressions'])}):")
        for item in diff["check_regressions"]:
            attempt = f" #{item['attempt']}" if "attempt" in item else ""
            lines.append(f"    - {item['task']}{attempt}: {item['check']}")

    if diff["added_tasks"]:
        lines.append(f"  ADDED TASKS: {', '.join(diff['added_tasks'])}")
    if diff["removed_tasks"]:
        lines.append(f"  MISSING BASELINE TASKS: {', '.join(diff['removed_tasks'])}")

    return "\n".join(lines)


def exceeds_regression_budget(diff: dict[str, Any], max_regression: float = 0.0) -> bool:
    """Return True when comparison violates the tolerated regression budget.

    Coverage gaps always fail. Zero tolerance also checks individual regressions.
    Positive budgets apply to first, common, all-attempt and last-attempt rates.
    """
    if _valid_number(max_regression) is None:
        raise ValueError(f"max_regression must be finite and >= 0, got {max_regression}")
    if diff.get("unverified_scoring") or diff.get("removed_tasks") or diff.get("coverage_errors"):
        return True
    if max_regression == 0.0:
        return diff["has_regression"]
    # Display rates are rounded to four decimals. Compare the original counts at the budget boundary.
    current, baseline = diff["current_summary"], diff["baseline_summary"]
    drops = [(len(diff["regressions"]) - len(diff["improvements"])) / diff["common_tasks"]]
    for passed, total in (
        ("tasks_passed", "tasks_total"),
        ("attempts_passed", "attempts_total"),
        ("final_passed", "tasks_total"),
    ):
        drops.append(baseline[passed] / baseline[total] - current[passed] / current[total])
    return max(drops) > max_regression + 1e-9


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
        check_output_path(args.json_out, args.current, args.baseline)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    diff = compare_scorecards(current, baseline)
    diff["max_regression"] = args.max_regression
    diff["regression_failed"] = exceeds_regression_budget(diff, args.max_regression)
    print(format_comparison_report(diff))

    if args.json_out:
        try:
            write_scorecard(Path(args.json_out), diff)
        except (OSError, ValueError) as exc:
            print(f"cannot write comparison {args.json_out}: {exc}", file=sys.stderr)
            return 2
        print(f"  wrote comparison JSON to {args.json_out}")

    if args.fail_on_regression and diff["regression_failed"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
