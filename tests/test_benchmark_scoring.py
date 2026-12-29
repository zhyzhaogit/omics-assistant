import json
import sys

import pytest

from scripts import benchmark_collect, benchmark_score
from scripts.benchmark_cases import cases
from scripts.benchmark_collect import INSTRUCTIONS, model_prompt
from scripts.benchmark_score import ARMS, hashes, score


@pytest.fixture
def report():
    records = {}
    for case in cases():
        records[case.name] = hashes(case)
        for arm in ARMS:
            records[case.name][arm] = {
                "csv": case.reference.decode(),
                "calls": 1,
                "tools": 1,
                "usage": {"input_tokens": 8, "output_tokens": 2, "total_tokens": 10},
                "complete": True,
                "checks": {"verified task execution": True},
            }
    return {"cases": records}


def test_model_receives_only_task_format_and_inputs():
    for case in cases():
        for arm, instruction in INSTRUCTIONS.items():
            files = "\n".join(f"{name}\n{data.decode()}" for name, data in case.files.items())
            assert model_prompt(case, arm) == f"{case.prompt}\n{instruction}\n\n{files}"
            assert case.reference.decode() not in model_prompt(case, arm)


def test_score_recomputes_csv_and_separates_execution_from_usage(report):
    record = report["cases"]["group_stats"]
    record["direct"]["csv"] = ""
    record["candidate"]["checks"] = {}
    record["python"]["complete"] = False
    result = score(report)
    assert result["direct"]["failed"] == ["group_stats"]
    assert result["candidate"]["passed"] == len(cases())
    assert result["candidate"]["unverified"] == ["group_stats"]
    assert result["python"]["usage"] is None
    assert result["base"]["usage"]["total_tokens"] == 10 * len(cases())


def test_mismatched_comparisons_are_rejected(report):
    case = report["cases"]["group_stats"]
    case["base"]["usage"]["total_tokens"] = 1
    with pytest.raises(ValueError, match="token counts"):
        score(report)
    case["input_sha256"] = {}
    with pytest.raises(ValueError, match="Case changed"):
        score(report)
    del report["cases"]["group_stats"]
    with pytest.raises(ValueError, match="complete case set"):
        score(report)


def test_collect_resume_and_package_first_attempts(tmp_path, monkeypatch):
    requests = []

    def collect(case, arm, target):
        requests.append((arm, case.name))
        return {
            **hashes(case),
            "content": "source" if arm == "python" else case.reference.decode(),
            "model": "test",
            "temperature": 0.2,
            "seconds": 1,
            "tools": 2,
            "checks": {"verified task execution": True},
            "usage": {"input_tokens": 12, "output_tokens": 5, "total_tokens": 17},
        }

    def execute(case, source, image):
        assert source == "source"
        return case.reference.decode()

    monkeypatch.setattr(benchmark_collect, "collect", collect)
    monkeypatch.setattr(benchmark_score, "execute", execute)
    for arm in ARMS:
        monkeypatch.setattr(sys, "argv", ["collect", arm, "target", str(tmp_path)])
        benchmark_collect.main()
        benchmark_collect.main()
    assert len(requests) == len(ARMS) * len(cases())
    report = benchmark_score.package(tmp_path, "test")
    assert all(row["passed"] == len(cases()) for row in score(report).values())
    path = tmp_path / "direct" / "group_stats.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "prompt_sha256": "stale"}))
    with pytest.raises(ValueError, match="Input mismatch"):
        benchmark_score.package(tmp_path, "test")
