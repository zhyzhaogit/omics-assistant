import json
from collections import Counter
from copy import deepcopy
from dataclasses import replace
from http.client import IncompleteRead

import pytest

from scripts import eval_skills as ev
from scripts.eval_skill_cases import CUSTOM, META, automatic_cases, check_table, rule_cases
from scripts.smoke_dev_stack import Response
from services.agent_runtime.app.native_agent.prompts import build_system_prompt
from services.agent_runtime.app.native_agent.skills import SkillRegistry
from services.agent_runtime.app.provenance import RunProvenanceTracker
from services.fusion_api.app.runtime_provenance import normalize_runtime_provenance
from services.skill_catalog import DEFAULT_SKILL_DIR


def test_selftest_uses_no_network(monkeypatch):
    monkeypatch.setattr(ev, "FusionClient", lambda *_: pytest.fail("live request"))
    assert ev.main(["--selftest"]) == 0


def test_extended_trials_cover_every_guide_outside_the_core():
    core = {case.target for case in automatic_cases() if case.target}
    extended = [case.target for case in ev.extended_cases()]
    assert len(set(extended)) == len(extended)
    assert set(extended) == ev.candidate_hashes().keys() - core


def test_balanced_randomized_blocks_preserve_paired_tasks():
    trials = ev.schedule(310)
    assert trials != ev.schedule(311)
    assert Counter(t.phase for t in trials) == {"auto": 90, "selected": 21, "disabled": 9, "rules": 18, "unrelated": 40}
    for repeat in (1, 2, 3):
        block = [t for t in trials if t.repeat == repeat and t.phase != "unrelated"]
        baseline = {t.case.name: t.case for t in block if t.arm == "baseline"}
        assert len(baseline) == 15
        for t in block:
            if t.phase != "rules":
                assert t.case == baseline[t.case.name]
                assert not t.case.target or t.case.target not in t.case.prompt
    assert Counter(t.case.name[:2] for t in trials if t.phase == "unrelated") == {"zh": 20, "en": 20}


def test_ab_truths_reject_rules_swapped_between_identical_prompts():
    cases = rule_cases()
    for a, b in zip(cases[::2], cases[1::2], strict=True):
        assert a.data == b.data and a.prompt == b.prompt and a.rule != b.rule
        with pytest.raises(ValueError):
            check_table(a.expected["result.csv"], b.expected["result.csv"].encode())


@pytest.mark.parametrize("bad", ["A,4\nB,0", "A,4\nB,NR", "A,4\nB,nan", "A,4\nA,4", "A,4", "A,4\nB,\nC,"])
def test_km_requires_exact_groups_and_blank_unreached_median(bad):
    case = next(c for c in automatic_cases() if c.name == "km")
    truth = case.expected["km_median_survival.csv"]
    with pytest.raises(ValueError):
        check_table(truth, ("group,median_survival_months\n" + bad).encode())


def test_km_truth_agrees_with_independent_replay():
    from scripts.replay_dossier import _check_km

    case = next(c for c in automatic_cases() if c.name == "km")
    risk = case.expected["km_risk.csv"]
    _check_km(case.data.encode(), risk.encode(), case.expected["km_median_survival.csv"].encode())
    with pytest.raises(ValueError):
        check_table(risk, risk.replace("A,2,4", "A,2,3").encode())


def skill_pair(name, call_id, **args):
    meta = {"tool_name": name, "tool_call_id": call_id}
    return [
        {"type": "tool_call_started", "run_id": "run", "content": json.dumps(args), "metadata": meta},
        {"type": "tool_result", "run_id": "run", "metadata": {**meta, "ok": True}},
    ]


def events_for(skills, searches=None):
    retrieval = {"status": "known", "skills": skills, "searches": searches or []}
    snapshot = {"run_id": "run", "retrieval": retrieval, "environment": {"python": "3.11.0"}}
    return [
        {
            "type": "trace",
            "run_id": "run",
            "metadata": {"phase": "runtime_provenance", "provenance": snapshot},
        },
        {"type": "final_answer", "run_id": "run", "content": "finished"},
        {"type": "done", "run_id": "run", "metadata": {"ok": True}},
    ]


@pytest.mark.parametrize("phase", ["auto", "selected", "rules"])
def test_real_normalized_runtime_distinguishes_read_and_preload(phase):
    case = rule_cases()[0] if phase == "rules" else next(c for c in automatic_cases() if c.name == "meta")
    trial = ev.Trial(phase, "candidate", case, 1)
    view, preloaded = SkillRegistry(know_how_dir=str(DEFAULT_SKILL_DIR)).build_run_view(
        {
            "selected_skill_ids": [] if phase == "auto" else [case.target],
            "custom_skills": [{"id": CUSTOM, "name": "rule", "content": case.rule}] if case.rule else [],
        }
    )
    tracker = RunProvenanceTracker(environment={})
    tracker.bind_run("run")
    deliveries = []
    build_system_prompt(skill_view=view, preloaded_skills=preloaded, skill_deliveries=deliveries)
    if phase == "auto":
        _, doc = view.read(case.target)
        doc["tool_call_id"] = "read"
        deliveries.append(doc)
    tracker.record_loaded_skills(deliveries, view.documents, view.know_how_dir)
    tracker.record_skill_matches([{"id": case.target}], "call")
    events = events_for([])
    events[0]["metadata"]["provenance"] = normalize_runtime_provenance(tracker.snapshot(), run_id="run")
    events[:0] = skill_pair("search_skills", "call")
    if phase == "auto":
        events[:0] = skill_pair("read_skill", "read", skill_id=case.target)
    source = view.documents[case.target]
    hashes = {
        case.target: [ev.digest(source["content"].encode()), ev.digest(source["content_without_metadata"].encode())]
    }
    result = ev.evidence(events, trial, hashes)
    assert result["target_verified"] and result["matches"] == [case.target]
    opposite = replace(trial, phase="selected" if phase == "auto" else "auto")
    assert not ev.evidence(events, opposite, hashes)["target_verified"]


@pytest.mark.parametrize(
    "change",
    [
        {"id": "other"},
        {"truncated": True},
        {"content_sha256": "bad"},
        {"delivered_sha256": "bad"},
        {"document_sha256": "bad"},
        {"delivery": "resource"},
        {"delivery": "read"},
    ],
)
def test_wrong_delivery_never_proves_selection(change):
    trial = next(t for t in ev.schedule(1) if t.phase == "selected" and t.case.target == META)
    doc, body = ev.BASELINE[META]
    item = {
        "id": META,
        "document_sha256": doc,
        "content_sha256": body,
        "delivered_sha256": body,
        "truncated": False,
        "delivery": "preload",
        **change,
    }
    assert not ev.evidence(events_for([item]), trial, ev.BASELINE)["target_verified"]


def test_search_without_read_and_cross_run_provenance():
    trial = next(t for t in ev.schedule(1) if t.phase == "disabled")
    events = skill_pair("search_skills", "s") + events_for([], [{"ids": [trial.case.target], "tool_call_id": "s"}])
    result = ev.evidence(events, trial, {})
    assert result["matches"] and not result["target_seen"]
    events[2]["metadata"]["provenance"]["run_id"] = "other"
    assert not ev.evidence(events, trial, {})["known"]


def trial_ids(trial):
    return {field: f"{field}-{trial.key}" for field in ("user_id", "session_id", "run_id")}


@pytest.fixture
def auto_trials():
    trials = [t for t in ev.schedule(310) if t.phase == "auto"]
    results = {}
    for t in trials:
        target = t.case.target
        delivered = bool(target) and (t.arm == "candidate" or target in ev.BASELINE)
        results[t.key] = {
            **trial_ids(t),
            "correct": True,
            "evidence": {"known": True, "target_verified": delivered, "target_seen": delivered},
        }
    return trials, results


def test_auto_rejects_previous_false_pass(auto_trials):
    trials, results = auto_trials
    for t in trials:
        if t.arm == "candidate":
            results[t.key]["evidence"] = {"known": True, "matches": [t.case.target], "target_verified": False}
            if not t.case.target or (
                t.repeat == 1 and t.case.name in {"duplicates", "interval", "meta", "km", "ora", "counts"}
            ):
                results[t.key]["correct"] = False
    summary = ev.report(trials, results)
    totals = summary["totals"]
    assert totals["auto-baseline"]["correct"] == 45
    candidate = totals["auto-candidate"]
    assert (candidate["correct"], candidate["first_correct"], candidate["correct_with_target"]) == (30, 6, 0)
    assert summary["paired_tasks"]["auto-candidate minus auto-baseline"]["losses"] == 9
    gates = summary["gates"]
    assert gates["new_tasks"] and all(gates[f"auto-candidate/{target}"] for target in ev.BASELINE)
    assert not any(
        gates[k] for k in ("auto_paired", "auto_first", "auto_correct", "auto_shared_delivery", "auto_new_delivery")
    )
    assert not summary["passed"] and not summary["violations"]


def test_auto_reference_counts_and_separate_delivery_floors(auto_trials):
    trials, results = auto_trials
    for key in (
        "auto-baseline-duplicates-1",
        "auto-candidate-duplicates-1",
        "auto-candidate-counts-1",
        "auto-candidate-counts-2",
    ):
        results[key]["evidence"] = {"known": True, "target_verified": False}
    summary = ev.report(trials, results)
    assert summary["passed"]
    assert summary["totals"]["auto-baseline"]["correct_with_target"] == 17
    candidate = summary["totals"]["auto-candidate"]
    assert (candidate["correct"], candidate["correct_with_target"]) == (45, 33)


@pytest.mark.parametrize("group,names", [("shared", ["duplicates", "meta"]), ("new", ["counts", "km", "ora"])])
def test_high_total_delivery_cannot_hide_one_group_regressing(auto_trials, group, names):
    trials, results = auto_trials
    for name in names:
        results[f"auto-candidate-{name}-1"]["evidence"] = {"known": True, "target_verified": False}
    summary = ev.report(trials, results)
    assert summary["totals"]["auto-candidate"]["correct_with_target"] >= 33
    assert not summary["passed"] and not summary["gates"][f"auto_{group}_delivery"]


def test_auto_compares_independent_repeats_by_task_and_first_score(auto_trials):
    trials, results = auto_trials
    results["auto-baseline-books-2"]["correct"] = False
    results["auto-candidate-books-3"]["correct"] = False
    assert ev.report(trials, results)["passed"]
    results["auto-candidate-books-3"]["correct"] = True
    results["auto-candidate-books-1"]["correct"] = False
    summary = ev.report(trials, results)
    assert not summary["passed"] and not summary["gates"]["auto_first"] and summary["gates"]["auto_paired"]
    results["auto-candidate-books-1"]["correct"] = True
    results["auto-candidate-stock-2"]["correct"] = False
    summary = ev.report(trials, results)
    assert not summary["passed"] and not summary["gates"]["auto_paired"] and summary["gates"]["auto_correct"]


def test_auto_first_loss_cannot_be_offset_by_another_task(auto_trials):
    trials, results = auto_trials
    for key in ("auto-baseline-km-2", "auto-candidate-km-1", "auto-baseline-books-1", "auto-candidate-books-2"):
        results[key]["correct"] = False
    summary = ev.report(trials, results)
    totals = summary["totals"]
    assert totals["auto-candidate"]["first_correct"] == totals["auto-baseline"]["first_correct"] == 14
    assert summary["first_regressions"] == ["km"]
    assert not summary["passed"] and not summary["gates"]["auto_first"]
    assert all(value for gate, value in summary["gates"].items() if gate != "auto_first")


def test_low_accuracy_cannot_pass_on_a_weak_baseline(auto_trials):
    trials, results = auto_trials
    for t in trials:
        if t.case.name in {"km", "ora", "travel", "books"} and t.repeat == 3:
            results[t.key]["correct"] = False
    summary = ev.report(trials, results)
    assert not summary["passed"] and [k for k, ok in summary["gates"].items() if not ok] == ["auto_correct"]


def test_auto_requires_complete_distinct_schedule_and_known_evidence(auto_trials):
    trials, results = auto_trials
    for subset in (trials[1:], trials[1:] + [trials[1]], [t for t in trials if t.arm == "candidate"]):
        summary = ev.report(subset, results)
        assert not summary["passed"] and not summary["gates"]["complete_schedule"]
    for evidence in (
        None,
        {},
        {"known": "false"},
        {"known": True, "invalid": ["bad read"]},
        {"known": True, "matches": None},
        {"known": True, "target_verified": "false"},
    ):
        results["auto-candidate-books-1"]["evidence"] = evidence
        summary = ev.report(trials, results)
        assert not summary["passed"] and "auto-candidate-books-1" in summary["violations"]


@pytest.mark.parametrize("phase", ["disabled", "unrelated"])
def test_clean_retrieval_cannot_hide_wrong_answers(phase):
    trials = [t for t in ev.schedule(310) if t.phase == phase]
    results = {
        t.key: {**trial_ids(t), "correct": True, "evidence": {"known": True, "target_seen": False}} for t in trials
    }
    assert ev.report(trials, results)["passed"]
    results[trials[0].key].update(correct=False, failure="wrong answer", invalid_trial=False)
    summary = ev.report(trials, results)
    assert not summary["passed"] and not summary["gates"][phase] and not summary["violations"]


def test_first_and_all_repetitions_preserved_even_if_last_succeeds():
    trials = [t for t in ev.schedule(1) if t.phase == "auto"]
    results = {
        t.key: {
            **trial_ids(t),
            "correct": t.case.name != "km" or t.repeat == 3 or t.arm == "baseline",
            "evidence": {"known": True},
        }
        for t in trials
    }
    summary = ev.report(trials, results)
    row = summary["by_task"]["km"]["auto-candidate"]
    assert not row["first"] and row["correct"] == 1 and not summary["passed"]
    assert summary["paired_tasks"]["auto-candidate minus auto-baseline"]["losses"] == 1


def test_unrelated_gate_counts_bodies_not_search_results():
    trials = [t for t in ev.schedule(1) if t.phase == "unrelated"]
    results = {
        t.key: {
            **trial_ids(t),
            "correct": True,
            "evidence": {"known": True, "matches": [META], "bodies": [META] if i < 2 else []},
        }
        for i, t in enumerate(trials)
    }
    assert ev.report(trials, results)["passed"]
    results[trials[2].key]["evidence"]["bodies"] = [META]
    assert not ev.report(trials, results)["passed"]


@pytest.fixture
def simulated(monkeypatch):
    clients = []
    cases = [*automatic_cases(), *rule_cases(), *ev.unrelated_cases(), *ev.extended_cases()]
    hashes = {case.target: ["file", "body"] for case in cases if case.target and case.target != CUSTOM}
    monkeypatch.setattr(ev, "candidate_hashes", lambda: hashes)

    class Client:
        error = ""

        def __init__(self, url, timeout):
            clients.append(self)
            self.url = url
            self.rule = ""
            self.disabled = ""
            self.upload = b""

        def csrf_token(self):
            return "token"

        def request(self, method, path, body=None, **kwargs):
            def response(data, status=200):
                return Response(status, json.dumps(data).encode())

            if path.endswith("/register"):
                self.username = body["username"]
                return response({"authenticated": True, "user": {"username": self.username, "id": self.username}})
            if method == "GET" and path.endswith("/skills"):
                source = ev.BASELINE if self.url.endswith("1001") else hashes
                return response(
                    {
                        "builtin_skills": [
                            {"id": sid, "sha256": pair[0], "enabled": True} for sid, pair in source.items()
                        ],
                        "user_skills": [],
                    }
                )
            if path.endswith("/sessions"):
                return response({"id": self.username})
            if method == "PATCH":
                self.disabled = path.split("/")[-1]
                return response({"id": self.disabled, "enabled": body["enabled"]})
            if path.endswith("/skills"):
                self.rule = body["content"]
                return response({"skill": body}, 201)
            assert self.username in path
            if "/files/upload?" in path:
                self.upload = body
                return response({"path": "uploads/" + path.split("=")[-1]}, 201)
            if path.endswith("/artifacts"):
                return response({"artifacts": self.artifacts})
            if path.endswith("/content"):
                if self.error == "truncated":
                    raise IncompleteRead(b"partial", 8)
                if self.error == "download":
                    return Response(503, b"")
                return Response(200, self.case.expected[path.split("/")[-2]].encode())
            pytest.fail(path)

        def stream_sse(self, path, body, csrf, on_event):
            self.case = next(
                c
                for c in cases
                if c.prompt == body["message"] and c.data.encode() == self.upload and c.rule == self.rule
            )
            self.selected = body.get("selected_skills")
            skills = []
            catalog = ev.BASELINE if self.url.endswith("1001") else hashes
            if self.selected or (self.case.target in catalog and not self.disabled):
                doc, content = (None, ev.digest(self.rule.encode())) if self.rule else catalog[self.case.target]
                skills = [
                    {
                        "id": self.case.target,
                        "delivery": "preload" if self.selected else "read",
                        "tool_call_id": None if self.selected else "read",
                        "truncated": False,
                        "content_sha256": content,
                        "document_sha256": doc,
                        "delivered_sha256": content,
                    }
                ]
            if self.disabled:
                assert not self.selected and self.disabled == self.case.target
            if self.error == "timeout":
                raise TimeoutError("deadline")
            events = events_for(skills)
            run_id = f"run-{self.username}"
            events[0]["metadata"]["provenance"]["run_id"] = run_id
            events[1]["content"] = self.case.answer or "finished"
            inputs = []
            if self.upload:
                inputs = [
                    {
                        "id": "upload",
                        "path": body["files"][0],
                        "name": self.case.filename,
                        "mime_type": "text/csv",
                        "size_bytes": len(self.upload),
                        "sha256": ev.digest(self.upload),
                    }
                ]
            context = {
                "inputs": inputs,
                "selected_skill_ids": self.selected or [],
                "disabled_builtin_skill_ids": [self.disabled] if self.disabled else [],
            }
            prefix = [{"type": "trace", "metadata": {"phase": "runtime_started", "task_context": context}}]
            if skills and not self.selected:
                prefix.extend(skill_pair("read_skill", "read", skill_id=self.case.target))
            if self.case.expected and self.error != "missing_execution":
                meta = {
                    "action_id": "action",
                    "language": "python",
                    "code_sha256": ev.digest(b"example"),
                    "environment": "Python 3.11.0",
                    "run_id": run_id,
                }
                prefix.extend(skill_pair("search_skills", "search"))
                events[0]["metadata"]["provenance"]["retrieval"]["searches"] = [{"ids": [], "tool_call_id": "search"}]
                prefix.extend(
                    [
                        {
                            "type": "tool_call_started",
                            "metadata": {"tool_name": "execute_code", "tool_call_id": "exec"},
                        },
                        {"type": "execution_started", "metadata": meta, "content": "example"},
                        {
                            "type": "execution_completed",
                            "metadata": {**meta, "ok": True, "exit_code": 0, "cancelled": False, "timed_out": False},
                        },
                        {
                            "type": "tool_result",
                            "metadata": {
                                "tool_name": "execute_code",
                                "tool_call_id": "exec",
                                "ok": True,
                                "action_id": "action",
                            },
                        },
                    ]
                )
            self.artifacts = []
            for name, content in self.case.expected.items():
                sha = ev.digest(content.encode())
                item = {
                    "id": name,
                    "name": name,
                    "path": f".artifacts/{run_id}/{sha}/{name}",
                    "sha256": sha,
                    "size_bytes": len(content.encode()),
                    "mime_type": "text/csv",
                }
                self.artifacts.append(item)
                prefix.append({"type": "artifact_created", "metadata": item})
            events = prefix + events
            for event in events:
                event.update(session_id=self.username, run_id=run_id)
            if self.error == "cancel":
                events[-1]["metadata"]["ok"] = False
            for event in events:
                on_event(event)
            return events

    monkeypatch.setattr(ev, "FusionClient", Client)
    return clients, Client


def args(directory):
    return [
        "--baseline-url",
        "http://localhost:1001",
        "--candidate-url",
        "http://localhost:1002",
        "--workers",
        "4",
        "--out-dir",
        str(directory),
    ]


def test_extended_matrix_requires_three_verified_preloads_and_two_correct_results(tmp_path, simulated):
    trials = ev.schedule(310, extended=True)
    clients, _ = simulated
    assert ev.main([*args(tmp_path), "--phase", "extended"]) == 0
    assert len(clients) == len(trials) == 252
    assert all(c.selected == [c.case.target] for c in clients)
    assert set(Counter(c.case.target for c in clients).values()) == {3}
    results = {t.key: json.loads((tmp_path / t.key / "result.json").read_text()) for t in trials}
    target = trials[0].case.target
    first, second, last = [results[t.key] for t in trials if t.case.target == target]
    first["correct"] = False
    assert ev.report(trials, results)["passed"]
    second["correct"] = False
    assert not ev.report(trials, results)["passed"]
    second["correct"] = True
    last["evidence"]["target_verified"] = False
    assert not ev.report(trials, results)["passed"]
    with pytest.raises(ValueError):
        check_table("duplicate\n1", b"duplicate\n1.0000001", exact_integers=True)


def test_full_offline_api_matrix_fresh_accounts_and_resume(tmp_path, simulated):
    review = tmp_path / "review"
    tmp_path = tmp_path / "source"
    clients, _ = simulated
    assert ev.main(args(tmp_path)) == 0
    assert len(clients) == 138
    assert len({c.username for c in clients}) == 138
    assert sum(c.selected is not None for c in clients) == 39
    assert sum(bool(c.disabled) for c in clients) == 9
    assert sum(c.url.endswith("1001") for c in clients) == 45
    assert ev.main(args(tmp_path)) == 0
    assert len(clients) == 138
    assert ev.main([*args(tmp_path), "--phase", "unrelated"]) == 0
    assert len(clients) == 178
    assert json.loads((tmp_path / "summary.json").read_text())["finished"] == 178
    assert ev.main(["--rescore", str(tmp_path), "--out-dir", str(review)]) == 0
    assert json.loads((review / "summary.json").read_text())["finished"] == 178
    with pytest.raises(SystemExit):
        ev.main([*args(tmp_path), "--timeout", "9"])
    assert len(clients) == 178


def test_resume_replays_raw_events_even_when_cached_score_passes(tmp_path, simulated):
    clients, _ = simulated
    cli = [*args(tmp_path), "--phase", "auto"]
    assert ev.main(cli) == 0
    trial_key = next(t.key for t in ev.schedule(310) if t.phase == "auto" and t.arm == "candidate")
    directory = tmp_path / trial_key
    events = directory / "events.jsonl"
    events.write_bytes(events.read_bytes() + b"{}\n")
    before = {f.name: f.read_bytes() for f in directory.iterdir()}
    assert ev.main(cli) == 1
    summary = json.loads((tmp_path / "summary.json").read_text())
    assert "event archive digest mismatch" in summary["failures"][trial_key]
    assert len(clients) == 90 and before == {f.name: f.read_bytes() for f in directory.iterdir()}


@pytest.mark.parametrize("error", ["download", "timeout", "cancel", "truncated"])
def test_failed_and_interrupted_trials_never_resubmitted(tmp_path, simulated, error):
    clients, client = simulated
    client.error = error
    cli = [*args(tmp_path), "--phase", "rules", "--limit", "1"]
    assert ev.main(cli) == 1
    first, second = [t for t in ev.schedule(310) if t.phase == "rules"][:2]
    failed = tmp_path / first.key / "result.json"
    original = failed.read_bytes()
    assert not json.loads(original)["correct"]
    (tmp_path / second.key).mkdir()
    client.error = ""
    assert ev.main(cli[:-2]) == 1
    assert len(clients) == 17 and failed.read_bytes() == original
    assert json.loads((tmp_path / second.key / "result.json").read_text())["failure"] == "interrupted"


def test_aliases_of_same_api_rejected_before_registration(tmp_path, simulated):
    with pytest.raises(SystemExit):
        ev.main([*args(tmp_path), "--candidate-url", "http://127.0.0.1:1001"])
    assert not simulated[0]


def test_reference_requires_version_path_and_bytes_and_does_not_replace_body():
    trial = next(t for t in ev.schedule(1) if t.phase == "selected" and t.case.name == "km")
    sid = trial.case.target
    hashes = {sid: ["file", "body"]}
    references = {sid: {"references/table.md": "text"}}
    item = {
        "id": sid,
        "delivery": "resource",
        "document_sha256": "file",
        "content_sha256": "body",
        "resource_path": "references/table.md",
        "resource_sha256": "text",
        "delivered_sha256": "text",
        "truncated": False,
    }
    item["tool_call_id"] = "ref"
    events = skill_pair("read_skill", "ref", skill_id=sid, resource_path=item["resource_path"]) + events_for([item])
    result = ev.evidence(events, trial, hashes, references)
    assert result["resources"] == [sid] and not result["target_verified"] and not result["invalid"]
    item["resource_sha256"] = "different"
    assert ev.evidence(events, trial, hashes, references)["invalid"] == [sid]


def test_disabled_correct_answer_cannot_hide_target_leak():
    trials = [t for t in ev.schedule(2) if t.phase == "disabled"]
    results = {
        t.key: {**trial_ids(t), "correct": True, "evidence": {"known": True, "target_seen": False}} for t in trials
    }
    assert ev.report(trials, results)["passed"]
    results[trials[0].key]["evidence"]["target_seen"] = True
    report = ev.report(trials, results)
    assert not report["passed"] and report["totals"]["disabled-candidate"]["correct"] == 9


def test_automatic_new_tasks_require_15_total_even_when_each_has_two():
    trials = [t for t in ev.schedule(310) if t.phase == "auto" and t.arm == "candidate"]
    results = {
        t.key: {**trial_ids(t), "correct": t.repeat != 3 or t.case.target in ev.BASELINE, "evidence": {"known": True}}
        for t in trials
    }
    assert not ev.report(trials, results)["gates"]["new_tasks"]
    for t in trials:
        if t.case.name in {"km", "ora", "cluster"}:
            results[t.key]["correct"] = True
    assert ev.report(trials, results)["gates"]["new_tasks"]


@pytest.mark.parametrize("phase", ["auto", "disabled", "unrelated"])
def test_infrastructure_failure_blocks_even_outside_accuracy_thresholds(phase):
    trials = [t for t in ev.schedule(310) if t.phase == phase]
    results = {
        t.key: {**trial_ids(t), "correct": True, "evidence": {"known": True, "target_seen": False}} for t in trials
    }
    failed = next(t for t in trials if t.phase != "auto" or t.case.name == "books")
    results[failed.key].update(correct=False, failure="HTTP 503", invalid_trial=True)
    summary = ev.report(trials, results)
    assert not summary["passed"] and failed.key in summary["violations"]


def test_cumulative_exit_includes_prior_phase_failure(tmp_path, simulated):
    _, client = simulated
    client.error = "truncated"
    assert ev.main([*args(tmp_path), "--phase", "rules"]) == 1
    client.error = ""
    assert ev.main([*args(tmp_path), "--phase", "selected"]) == 1
    summary = json.loads((tmp_path / "summary.json").read_text())
    assert summary["gates"]["selected"] and not summary["passed"]
    assert summary["finished"] == 39 and len(summary["failures"]) == 18


@pytest.mark.parametrize(
    "defect", ["missing", "wrong_id", "wrong_skill", "failed", "other_run", "duplicate", "reversed"]
)
def test_body_checksum_alone_cannot_prove_a_read(defect):
    trial = next(t for t in ev.schedule(1) if t.phase == "auto" and t.arm == "candidate" and t.case.target == META)
    doc, body = ev.BASELINE[META]
    item = {
        "id": META,
        "delivery": "read",
        "tool_call_id": "c",
        "document_sha256": doc,
        "content_sha256": body,
        "delivered_sha256": body,
        "truncated": False,
    }
    pair = skill_pair("read_skill", "c", skill_id=META)
    if defect == "missing":
        pair = []
    if defect == "wrong_id":
        item["tool_call_id"] = "unbound"
    if defect == "wrong_skill":
        pair[0]["content"] = json.dumps({"skill_id": "other"})
    if defect == "failed":
        pair[1]["metadata"]["ok"] = False
    if defect == "other_run":
        pair[0]["run_id"] = "other"
    if defect == "duplicate":
        pair *= 2
    if defect == "reversed":
        pair.reverse()
    if defect in {"other_run", "duplicate", "reversed"}:
        with pytest.raises(ValueError):
            ev.evidence(pair + events_for([item]), trial, ev.BASELINE)
    else:
        assert not ev.evidence(pair + events_for([item]), trial, ev.BASELINE)["target_verified"]


@pytest.mark.parametrize("value", ["4.0000001", "3.9999999", "4.000000000000000001"])
def test_count_columns_reject_fractional_values_inside_float_tolerance(value):
    case = next(c for c in automatic_cases() if c.name == "km")
    risk = case.expected["km_risk.csv"]
    with pytest.raises(ValueError):
        check_table(risk, risk.replace("A,2,4", f"A,2,{value}").encode())
    check_table("k,estimate\n3,2", b"k,estimate\n3.0,2.0000001")


def review_args(source, out):
    return ["--rescore", str(source), "--out-dir", str(out), "--phase", "selected"]


def test_rescore_replays_sse_and_tables_without_any_requests_or_source_writes(tmp_path, simulated, monkeypatch):
    source = tmp_path / "source"
    target = tmp_path / "review"
    assert ev.main([*args(source), "--phase", "selected"]) == 0
    monkeypatch.setattr(ev, "FusionClient", lambda *_: pytest.fail("network"))

    def snapshot():
        return {f.relative_to(source): f.read_bytes() for f in source.rglob("*") if f.is_file()}

    before = snapshot()
    assert ev.main(review_args(source, target)) == 0
    assert len(list(target.glob("*/result.json"))) == 21
    km = json.loads((target / "selected-candidate-km-1" / "result.json").read_text())
    assert km["execution_receipt"]["method"] == "kaplan_meier/v1" and not km["execution_receipt"]["missing"]
    assert km["original"]["correct"] and km["correct"]
    assert km["telemetry"]["tool_calls"] == 2 and km["telemetry"]["execution_count"] == 1
    for path in (source, source / "nested", target):
        with pytest.raises(SystemExit):
            ev.main(review_args(source, path))
    assert before == snapshot()


def test_rescore_preserves_original_failure_and_detects_corrupted_trials(tmp_path, simulated):
    source = tmp_path / "source"
    target = tmp_path / "review"
    assert ev.main([*args(source), "--phase", "selected"]) == 0

    def edit_events(name, modify):
        # Initial PR3 archives predate the SSE checksum. Exercise the semantic checks as well.
        result_path = source / name / "result.json"
        old = json.loads(result_path.read_text())
        old.pop("events_sha256")
        result_path.write_text(json.dumps(old))
        path = source / name / "events.jsonl"
        events = list(map(json.loads, path.read_text().splitlines()))
        modify(events)
        path.write_text("".join(json.dumps(e) + "\n" for e in events))

    edit_events(
        "selected-candidate-km-1",
        lambda es: next(e for e in es if e["type"] == "execution_completed")["metadata"].update(action_id="wrong"),
    )
    edit_events(
        "selected-candidate-km-2",
        lambda es: next(e for e in es if e["type"] == "execution_started").update(content="changed"),
    )
    edit_events(
        "selected-candidate-km-3", lambda es: es[0]["metadata"]["task_context"]["inputs"][0].update(sha256="wrong")
    )
    edit_events("selected-candidate-ora-1", lambda es: es[0].update(session_id="foreign"))
    edit_events("selected-candidate-ora-2", lambda es: es[-1].update(run_id="foreign"))
    edit_events("selected-candidate-ora-3", lambda es: es[-1]["metadata"].update(ok=False))
    for index, kind in enumerate(("run_cancelled", "failure_converged"), start=1):
        edit_events(
            f"selected-candidate-counts-{index}",
            lambda es, kind=kind: es.insert(-1, {**es[-1], "type": kind, "metadata": {}}),
        )
    csv_path = source / "selected-candidate-meta-1" / "result.csv"
    csv_path.write_bytes(csv_path.read_bytes() + b"\n")
    first = source / "selected-candidate-meta-2" / "result.json"
    old = json.loads(first.read_text())
    old.update(correct=False, failure="original timeout")
    first.write_text(json.dumps(old))
    assert ev.main(review_args(source, target)) == 1
    summary = json.loads((target / "summary.json").read_text())
    assert len(summary["violations"]) == len(summary["failures"]) == 10
    assert "run_cancelled" in summary["failures"]["selected-candidate-counts-1"]
    assert "failure_converged" in summary["failures"]["selected-candidate-counts-2"]
    assert "execution_completed" in summary["failures"]["selected-candidate-km-1"]
    assert "code_sha256" in summary["failures"]["selected-candidate-km-2"]
    assert "original timeout" in summary["failures"]["selected-candidate-meta-2"]
    assert len(list(target.glob("*/result.json"))) == 21


def test_rescore_rejects_changed_frozen_inputs_before_creating_output(tmp_path, simulated):
    source = tmp_path / "source"
    assert ev.main([*args(source), "--phase", "selected", "--limit", "1"]) == 1
    manifest = source / "manifest.json"
    data = json.loads(manifest.read_text())
    data["trials"]["selected-candidate-km-1"]["case"]["data"] += "changed"
    manifest.write_text(json.dumps(data))
    with pytest.raises(SystemExit):
        ev.main(review_args(source, tmp_path / "review"))
    assert not (tmp_path / "review").exists()


def test_correct_csv_without_execution_is_not_a_verified_table(tmp_path, simulated):
    _, client = simulated
    client.error = "missing_execution"
    assert ev.main([*args(tmp_path), "--phase", "selected"]) == 1
    summary = json.loads((tmp_path / "summary.json").read_text())
    assert len(summary["violations"]) == 21
    assert all("successful_execution" in error for error in summary["failures"].values())


@pytest.mark.parametrize("case", ["km", "counts"])
def test_tool_result_must_link_to_the_original_execution(tmp_path, simulated, case):
    source = tmp_path / "source"
    assert ev.main([*args(source), "--phase", "selected"]) == 0
    trial = next(t for t in ev.schedule(310) if t.key == f"selected-candidate-{case}-1")
    directory = source / trial.key
    events = list(map(json.loads, (directory / "events.jsonl").read_text().splitlines()))
    config = json.loads((source / "manifest.json").read_text())
    result = json.loads((directory / "result.json").read_text())
    result["original"] = result.copy()
    completion = next(e for e in events if e["type"] == "tool_result" and e["metadata"]["tool_name"] == "execute_code")
    completion["metadata"]["tool_call_id"] = "wrong"
    with pytest.raises(ValueError, match="execution tool call"):
        ev.score_events(trial, config, events, result, directory)


def test_retry_must_close_the_correct_call_before_counting_its_result(tmp_path, simulated):
    assert ev.main([*args(tmp_path), "--phase", "selected", "--limit", "1"]) == 1
    (directory,) = (path for path in tmp_path.iterdir() if path.is_dir())
    trial = next(t for t in ev.schedule(310) if t.key == directory.name)
    config = json.loads((tmp_path / "manifest.json").read_text())
    result = json.loads((directory / "result.json").read_text())
    result["original"] = result.copy()
    events = list(map(json.loads, (directory / "events.jsonl").read_text().splitlines()))
    start = next(i for i, e in enumerate(events) if e["type"] == "execution_started") - 1
    failed = deepcopy(events[start : start + 4])
    failed[0]["metadata"]["tool_call_id"] = "first"
    for event in failed[1:]:
        event["metadata"]["action_id"] = "first-action"
    failed[2]["metadata"].update(ok=False, exit_code=1)
    failed[3]["metadata"].update(ok=False, tool_call_id="first")
    retry = events[:start] + failed + events[start:]
    ev.score_events(trial, config, retry, result, directory)
    retry[start + 7]["metadata"]["tool_call_id"] = "first"
    with pytest.raises(ValueError, match="execution tool call"):
        ev.score_events(trial, config, retry, result, directory)
    unfinished = events[:start] + failed[:1] + events[start:]
    with pytest.raises(ValueError, match="unfinished execution"):
        ev.score_events(trial, config, unfinished, result, directory)
    early = sorted(events, key=lambda e: e["type"] != "artifact_created")
    with pytest.raises(ValueError, match="before successful execution"):
        ev.score_events(trial, config, early, result, directory)


@pytest.mark.parametrize("field", ["user_id", "session_id", "run_id"])
def test_reusing_one_trial_identity_invalidates_both_slots(field):
    trials = [t for t in ev.schedule(310) if t.phase == "selected"]
    results = {
        t.key: {**trial_ids(t), "correct": True, "evidence": {"known": True, "target_verified": True}} for t in trials
    }
    keys = [t.key for t in trials if t.case.name == "km"]
    results[keys[1]][field] = results[keys[0]][field]
    summary = ev.report(trials, results)
    assert not summary["passed"] and set(summary["violations"]) == set(keys[:2])
    assert summary["by_task"]["km"]["selected-candidate"]["correct_with_target"] == 1
    results[keys[1]][field] = ""
    summary = ev.report(trials, results)
    assert not summary["passed"] and set(summary["violations"]) == {keys[1]}


def test_result_and_delivery_must_coincide_to_count_as_verified_and_correct():
    trials = [t for t in ev.schedule(310) if t.phase == "auto" and t.arm == "candidate"]
    results = {
        t.key: {
            **trial_ids(t),
            "correct": t.repeat != 2,
            "evidence": {"known": True, "target_verified": t.repeat != 1 and bool(t.case.target)},
        }
        for t in trials
    }
    summary = ev.report(trials, results)
    row = summary["by_task"]["km"]["auto-candidate"]
    assert row["correct"] == row["verified"] == 2 and row["correct_with_target"] == 1
    assert summary["totals"]["auto-candidate"]["correct_with_target"] == 12
    results["auto-candidate-km-3"]["evidence"]["invalid"] = ["unmatched read"]
    assert ev.report(trials, results)["by_task"]["km"]["auto-candidate"]["correct_with_target"] == 0
