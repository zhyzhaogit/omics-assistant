#!/usr/bin/env python3
"""Run the synthetic differential-expression evaluation and print its event trace."""

import argparse
import sys

sys.path.insert(0, ".")
from scripts.eval_domain import BASE_URL, TASKS, run_task_live
from scripts.smoke_dev_stack import StackUnavailable


def print_event(event: dict) -> None:
    phase = (event.get("metadata") or {}).get("phase", "")
    body = (event.get("content") or "")[:160].replace("\n", " ")
    print(f"[{event.get('type', '?')}] {body} {phase}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=BASE_URL)
    args = parser.parse_args()
    task = next(task for task in TASKS if task["name"] == "de_analysis")
    try:
        result = run_task_live(task, args.base_url, chat_timeout=540, on_event=print_event)
    except StackUnavailable as exc:
        print(f"stack unavailable: {exc}", file=sys.stderr)
        return 2
    print(f"--- finished in {result.duration_s:.1f}s, artifacts: {result.artifacts}")
    print(result.answer[:600])
    for check in result.checks:
        print(f"{'PASS' if check.ok else 'FAIL'} {check.name} {check.detail}")
    return 0 if result.passed else 1


if __name__ == "__main__":
    sys.exit(main())
