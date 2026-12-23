from collections import Counter

from scripts.eval_domain import TASKS, Check, TaskResult, extract_telemetry, selftest, summarize_scorecard


def test_eval_suite_has_25_unique_tasks_across_four_categories():
    assert len(TASKS) == 25
    names = [task["name"] for task in TASKS]
    assert len(set(names)) == 25
    counts = Counter(task["category"] for task in TASKS)
    assert counts == {
        "core": 10,
        "anti_hallucination": 8,
        "self_heal": 3,
        "cheminformatics": 4,
    }


def test_eval_selftest_fixtures_all_pass():
    assert selftest() == 0


def test_eval_telemetry_and_scorecard_summary():
    events = [
        {"type": "execution_started", "content": "step1"},
        {"type": "execution_completed", "metadata": {"ok": False, "exit_code": 1}},
        {"type": "execution_started", "content": "step2"},
        {"type": "execution_completed", "metadata": {"ok": True, "exit_code": 0}},
        {
            "type": "done",
            "metadata": {
                "ok": True,
                "execution_failures": 1,
                "self_heal_recovered": True,
                "usage": {"generate_calls": 3, "input_tokens": 500, "output_tokens": 120, "total_tokens": 620},
            },
        },
    ]
    telemetry = extract_telemetry(events)
    assert telemetry["tool_calls"] == 2
    assert telemetry["execution_failures"] == 1
    assert telemetry["self_heal_recovered"] is True
    assert telemetry["total_tokens"] == 620

    summary = summarize_scorecard(
        [
            (
                "de_analysis",
                [
                    TaskResult(
                        "de_analysis",
                        True,
                        42.0,
                        [Check("ok", True)],
                        tool_calls=2,
                        category="core",
                        execution_failures=1,
                        self_heal_recovered=True,
                        input_tokens=500,
                        output_tokens=120,
                        total_tokens=620,
                    )
                ],
            ),
            (
                "missing_file_honesty",
                [
                    TaskResult(
                        "missing_file_honesty",
                        True,
                        12.0,
                        [Check("honest", True)],
                        tool_calls=1,
                        category="anti_hallucination",
                    )
                ],
            ),
        ]
    )
    assert summary["tasks_passed"] == 2
    assert summary["tasks_total"] == 2
    assert summary["completion_rate"] == 1.0
    assert summary["self_heal_recovered"] == 1
    assert summary["total_tokens"] == 620
