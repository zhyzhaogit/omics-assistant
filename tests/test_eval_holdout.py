import hashlib
import json

import pytest

from scripts import eval_holdout
from scripts.eval_compare import load_scorecard, scorecard_coverage_errors
from scripts.eval_domain import Check, TaskResult


@pytest.fixture
def case():
    return eval_holdout.Case(
        id="example",
        prompt="Read inputs.csv and return result.csv.",
        inputs={"inputs.csv": "id,n\nA,4\nB,3\n"},
        output="result.csv",
        key="id",
        expected=[{"id": "A", "result": 2.0}, {"id": "B", "result": 1.5}],
        atol=1e-6,
    )


def test_private_reference_grading_rejects_partial_and_ambiguous_outputs(case):
    raw = b"result,id\n1.5000001,B\n2,A\n"
    assert case.matches(raw)
    for broken in [
        raw + b"2,A\n",
        raw.replace(b"2,A", b"2,B"),
        raw.replace(b"2,A", b""),
        raw.replace(b"1.5000001", b"NaN"),
        raw.replace(b"1.5000001", b"1.50001"),
        raw.replace(b"result,id", b"id,id"),
        raw.replace(b"2,A", b"2,A,Z"),
    ]:
        assert not case.matches(broken)
    artifact = {"name": "result.csv", "sha256": hashlib.sha256(raw).hexdigest()}
    for artifacts in ([], [{"name": "result.csv"}], [artifact, artifact]):
        assert not case.grade(artifacts, lambda _: raw, "", None)[0].ok
    assert case.grade([artifact], lambda _: raw, "", None)[0].ok


def test_digest_before_submission_and_single_attempt_scorecard(case, tmp_path, monkeypatch):
    path = tmp_path / "deck.json"
    path.write_text(json.dumps({"version": 1, "cases": [case.model_dump()]}))
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    out = tmp_path / "results.json"
    args = ["--deck", str(path), "--json-out", str(out), "--base-url", "http://localhost", "--sha256"]
    calls = []

    def submit(task, url, timeout):
        calls.append(task["name"])
        files, truth = task["bundle"]()
        assert truth is None and files == [("inputs.csv", case.inputs["inputs.csv"].encode(), "text/csv")]
        assert task["prompt"] == case.prompt
        return TaskResult(task["name"], False, 1.0, [Check("table", False, "private detail")], answer="private answer")

    monkeypatch.setattr(eval_holdout, "run_task_live", submit)
    with pytest.raises(ValueError, match="digest"):
        eval_holdout.main([*args, "0" * 64])
    assert not calls
    assert eval_holdout.main([*args, digest]) == 1
    with pytest.raises(FileExistsError):
        eval_holdout.main([*args, digest])
    assert calls == ["example"]
    assert "private" not in out.read_text()
    score = load_scorecard(out)
    assert score["suite"] == "holdout" and score["suite_version"] == 1
    assert "example: failed holdout attempt" in scorecard_coverage_errors(score)
    assert score["deck_sha256"] == digest and score["attempts_total"] == 1 and score["tasks_passed"] == 0


def test_duplicate_case_identity_is_rejected(case, tmp_path):
    path = tmp_path / "deck.json"
    path.write_text(json.dumps({"version": 1, "cases": [case.model_dump()] * 2}))
    with pytest.raises(ValueError, match="duplicate holdout case"):
        eval_holdout.load_deck(path, hashlib.sha256(path.read_bytes()).hexdigest())
