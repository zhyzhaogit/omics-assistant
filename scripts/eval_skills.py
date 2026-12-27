"""Paired skill trials. Run from the repo root with two isolated, registration-enabled stacks.

Use --selftest offline. Live default runs 138 trials. --phase auto/selected/disabled/rules
or unrelated schedules a subset. Use --phase extended in its own directory for the
remaining guides (one explicit-selection task per guide, three repetitions).
Resume with the same directory and settings. Started
slots are never resubmitted. --rescore SOURCE --out-dir NEW checks frozen trials offline. For a retest use a fresh directory and keep the old one.
"""

from __future__ import annotations

import argparse
import csv
import fcntl
import hashlib
import json
import math
import random
import re
import secrets
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import asdict, dataclass
from http.client import HTTPException
from pathlib import Path
from urllib.parse import quote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.eval_domain import extract_telemetry
from scripts.eval_skill_cases import (
    CLAIMS,
    CUSTOM,
    META,
    OUTPUTS,
    TOLERANCE,
    Case,
    automatic_cases,
    check_table,
    rule_cases,
    table,
    unrelated_cases,
)
from scripts.replay_dossier import _check_km, _unique_object
from scripts.smoke_dev_stack import FusionClient, StackUnavailable, stream_failure, temporary_password
from services.fusion_api.app.main_models import EventRecord, RunRecord, StoredFile
from services.fusion_api.app.run_evidence import chat_execution_receipt
from services.skill_catalog import CATALOG_NAME, DEFAULT_SKILL_DIR, load_skill_documents, safe_file

# Whole file and stripped body digests from the three built-ins at 5340677.
BASELINE = {
    OUTPUTS: [
        "2b4296a32e3f567779d2c309f896d0619b720ec666abc3133732472484a7c963",
        "d4f58e8c4dc60e02fcf21556022a6e32fbc820ab15a90854abc28076ccbeef72",
    ],
    CLAIMS: [
        "2b38f8fff838b6fdf7a5d10800cd615632947e98c5a72490850dc993515b57a5",
        "c5130b56b6571416b9d85b37ab324859148aa57cd84613b0f09eb9915f0340b6",
    ],
    META: [
        "f0d5932e9fe98766e6eb12442ce0a8e4f473675dd7fa2690dfb72645b2405fac",
        "235bd3474f7f38afb94aee2b663564aa8c5b74871c0b57b530ed5456ef9c2dbf",
    ],
}
PHASES = ("auto", "selected", "disabled", "rules", "unrelated")
EXTENDED_COUNT = 84


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class Trial:
    phase: str
    arm: str
    case: Case
    repeat: int

    @property
    def key(self) -> str:
        return f"{self.phase}-{self.arm}-{self.case.name}-{self.repeat}"

    @property
    def version(self) -> str:
        return "baseline" if self.arm == "baseline" else "candidate"

    @property
    def selected(self) -> bool:
        return self.phase in {"selected", "rules", "extended"}


def extended_cases() -> list[Case]:
    root = Path(__file__).resolve().parents[1] / "tests/fixtures"
    cases = {}
    for path in sorted(root.glob("skill-trials-*.json")):
        for sid, values in json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object).items():
            if sid in cases or not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", sid):
                raise ValueError(f"Invalid or duplicate extension: {sid}")
            if set(values) != {"question", "data", "truth"} or not all(values.values()):
                raise ValueError(f"Expected a question, input and answer key for {sid}")
            cases[sid] = table(sid, sid, **values)
    if len(cases) != EXTENDED_COUNT:
        raise ValueError(f"Expected {EXTENDED_COUNT} extended tasks, found {len(cases)}")
    return list(cases.values())


def schedule(seed: int, *, extended: bool = False) -> list[Trial]:
    rng = random.Random(seed)
    if extended:
        tasks = extended_cases()
        return [
            Trial("extended", "candidate", case, repeat)
            for repeat in range(1, 4)
            for case in rng.sample(tasks, len(tasks))
        ]
    cases = automatic_cases()
    rules = rule_cases()
    trials = []
    for repeat in range(1, 4):
        block = []
        for case in cases:
            for arm in ("baseline", "candidate"):
                block.append(Trial("auto", arm, case, repeat))
            if case.name == "meta" or (case.target and case.target not in BASELINE):
                block.append(Trial("selected", "candidate", case, repeat))
            if case.name in {"meta", "km", "ora"}:
                block.append(Trial("disabled", "candidate", case, repeat))
        for i, case in enumerate(rules):
            block.append(Trial("rules", "AB"[i % 2], case, repeat))
        rng.shuffle(block)
        trials.extend(block)
    trials.extend(Trial("unrelated", "candidate", case, 1) for case in unrelated_cases())
    return trials


def candidate_hashes() -> dict:
    catalog = json.loads((DEFAULT_SKILL_DIR / CATALOG_NAME).read_text())
    expected = {doc["id"]: doc["sha256"] for doc in catalog["documents"]}
    documents = load_skill_documents(DEFAULT_SKILL_DIR)
    actual = {sid: digest(doc["content"].encode()) for sid, doc in documents.items()}
    if actual != expected:
        raise ValueError("candidate library differs from catalog")
    missing = {case.target for case in automatic_cases() if case.target} - actual.keys()
    if missing:
        raise ValueError(f"missing candidate skills {sorted(missing)}")
    return {sid: [actual[sid], digest(doc["content_without_metadata"].encode())] for sid, doc in documents.items()}


def reference_hashes() -> dict:
    # These trials only exercise independently authored text references.
    documents = load_skill_documents(DEFAULT_SKILL_DIR)
    return {
        sid: {path: digest(safe_file(Path(doc["skill_dir"]), path).read_bytes()) for path in doc["references"]}
        for sid, doc in documents.items()
        if doc["references"]
    }


def skill_calls(events: list[dict], run_id: str) -> dict:
    """Match successful skill tool results to earlier calls, including their requested ID."""
    started = {}
    seen = set()
    calls = {}
    for event in events:
        if event.get("run_id") != run_id or event["type"] not in ("tool_call_started", "tool_result"):
            continue
        meta = event["metadata"]
        name = meta.get("tool_name")
        if name not in ("read_skill", "search_skills"):
            continue
        key = meta.get("tool_call_id")
        if not isinstance(key, str) or not key.strip():
            raise ValueError("missing skill tool call ID")
        if event["type"] == "tool_call_started":
            if key in seen:
                raise ValueError("duplicate skill tool call")
            seen.add(key)
            started[key] = (name, event)
            continue
        if key not in started:
            raise ValueError("unmatched skill tool result")
        tool, start = started.pop(key)
        if name != tool:
            raise ValueError("mismatched skill tool result")
        if meta.get("ok") is True:
            args = json.loads(start["content"], object_pairs_hook=_unique_object) if name == "read_skill" else {}
            calls[key] = (name, args.get("skill_id"), args.get("resource_path") or None)
    if started:
        raise ValueError("unfinished skill call")
    return calls


def evidence(events: list[dict], trial: Trial, hashes: dict, references: dict | None = None) -> dict:
    """Require an unambiguous snapshot after the tool calls and before commit."""
    return retrieval_evidence(
        events,
        hashes,
        references,
        target=trial.case.target,
        version=trial.version,
        selected=trial.selected,
        rule=trial.case.rule,
    )


def retrieval_evidence(
    events: list[dict],
    hashes: dict,
    references: dict | None,
    *,
    target: str,
    version: str,
    selected: bool,
    rule: str = "",
) -> dict:
    done = next(e for e in reversed(events) if e["type"] == "done")
    rid = done["run_id"]
    snapshots = [
        (i, event["metadata"].get("provenance"))
        for i, event in enumerate(events)
        if event["type"] == "trace" and (event.get("metadata") or {}).get("phase") == "runtime_provenance"
    ]
    if len(snapshots) != 1:
        return {"known": False, "error": "missing or ambiguous provenance"}
    index, snapshot = snapshots[0]
    if (
        not rid
        or not snapshot
        or snapshot.get("run_id") != rid
        or events[index].get("run_id") != rid
        or index >= events.index(done)
        or any(e["type"] == "tool_call_started" for e in events[index:])
    ):
        return {"known": False, "error": "missing or mismatched provenance"}
    retrieval = snapshot.get("retrieval", {})
    skills = retrieval.get("skills")
    if retrieval.get("status") != "known" or not isinstance(skills, list):
        return {"known": False, "error": "unknown retrieval"}
    calls = skill_calls(events[:index], rid)
    bodies = []
    verified = []
    invalid = []
    matches = [sid for search in retrieval.get("searches", []) for sid in search["ids"]]
    resources = []
    if version == "candidate":
        for search in retrieval.get("searches", []):
            if calls.pop(search.get("tool_call_id"), None) != ("search_skills", None, None):
                invalid.append("search_skills")
    for item in skills:
        sid = item["id"]
        mode = item.get("delivery")
        if version == "baseline":
            # v3.0 deduplicates by skill ID and omits call IDs in its snapshot.
            mode = "legacy"
            if ("read_skill", sid, None) not in calls.values():
                invalid.append(sid)
        elif mode in {"read", "resource"}:
            requested = calls.pop(item.get("tool_call_id"), None)
            if requested != ("read_skill", sid, item.get("resource_path") if mode == "resource" else None):
                invalid.append(sid)
                bodies.append(sid)
                continue
        elif mode == "preload" and (item.get("tool_call_id") or not selected or sid != target):
            invalid.append(sid)
        if mode == "resource":
            resources.append(sid)
            reference = (references or {}).get(sid, {}).get(item.get("resource_path"))
            if (
                not reference
                or item.get("resource_sha256") != reference
                or item.get("delivered_sha256") != reference
                or item.get("truncated") is not False
                or hashes.get(sid) != [item.get("document_sha256"), item.get("content_sha256")]
            ):
                invalid.append(sid)
            continue
        bodies.append(sid)
        expected = hashes.get(sid)
        if sid == CUSTOM and rule:
            expected = [None, digest(rule.encode())]
        if (
            not expected
            or [item.get("document_sha256"), item.get("content_sha256")] != expected
            or (
                version == "candidate"
                and (
                    mode not in {"preload", "read"}
                    or item.get("delivered_sha256") != expected[1]
                    or item.get("truncated") is not False
                )
            )
        ):
            invalid.append(sid)
        elif sid == target:
            verified.append(mode)
    if version == "candidate":
        invalid.extend(sid or tool for tool, sid, _ in calls.values())
    required = "preload" if selected else "read"
    if version == "baseline":
        required = "legacy"
    return {
        "known": True,
        "matches": matches,
        "search_observable": version == "candidate",
        "bodies": bodies,
        "verified_modes": verified,
        "invalid": invalid,
        "target_verified": required in verified and target not in invalid,
        "resources": resources,
        "target_seen": target in bodies + resources,
        "model": snapshot.get("environment", {}).get("model"),
    }


def request(client: FusionClient, method: str, path: str, body=None, *, status=200):
    kwargs = {} if method == "GET" else {"csrf": client.csrf_token()}
    if isinstance(body, bytes):
        kwargs["content_type"] = "text/csv"
    response = client.request(method, "/api/v1" + path, body, **kwargs)
    if response.status != status:
        raise ValueError(f"{method} {path} HTTP {response.status}")
    return response


def prepare(client: FusionClient, trial: Trial, result: dict, hashes: dict) -> tuple[str, dict]:
    case = trial.case
    registration = request(
        client,
        "POST",
        "/auth/register",
        {"username": result["username"], "password": temporary_password(), "display_name": "Skill trial"},
    ).json()
    if registration["user"]["username"] != result["username"] or registration["authenticated"] is not True:
        raise ValueError("registration identity mismatch")
    result["user_id"] = registration["user"]["id"]
    catalog = request(client, "GET", "/skills").json()
    actual = {item["id"]: item["sha256"] for item in catalog["builtin_skills"] if item["enabled"]}
    if catalog["user_skills"] or actual != {sid: pair[0] for sid, pair in hashes.items()}:
        raise ValueError("unexpected account skills or wrong API catalog")
    sid = request(client, "POST", "/sessions", {}).json()["id"]
    result["session_id"] = sid
    root = f"/sessions/{quote(sid, safe='')}"
    message = {"message": case.prompt, "files": []}
    if trial.phase == "disabled":
        toggle = request(client, "PATCH", f"/skills/builtin/{case.target}", {"enabled": False}).json()
        if toggle != {"id": case.target, "enabled": False}:
            raise ValueError("disable not confirmed")
    if case.rule:
        skill = request(
            client,
            "POST",
            "/skills",
            {"slug": CUSTOM.split(":")[1], "name": "汇总规则", "content": case.rule, "enabled": True},
            status=201,
        ).json()["skill"]
        if f"custom:{skill['slug']}" != CUSTOM or skill["content"] != case.rule:
            raise ValueError("custom rule mismatch")
    if trial.selected:
        message["selected_skills"] = [case.target]
    if case.data:
        uploaded = request(
            client, "POST", f"{root}/files/upload?filename={case.filename}", case.data.encode(), status=201
        ).json()
        if not uploaded.get("path") or uploaded.get("sha256") and uploaded["sha256"] != result["input_sha256"]:
            raise ValueError("upload mismatch")
        message["files"].append(uploaded["path"])
    return root, message


class IncorrectAnswer(ValueError):
    """A completed trial with an incorrect answer still counts in its task denominator."""


TRIAL_ERRORS = (StackUnavailable, HTTPException, OSError, ValueError, KeyError, TypeError, AttributeError, csv.Error)


def execution_receipt(events, inputs, artifacts, result, *, require_km: bool):
    run = RunRecord(result["run_id"], result["session_id"])
    records = [
        EventRecord("", e["run_id"], e["session_id"], i, e["type"], e, metadata=e["metadata"])
        for i, e in enumerate(events)
        if e["type"] in ("execution_started", "execution_completed", "trace")
    ]

    def files(items):
        return [
            StoredFile(**{k: item[k] for k in ("id", "name", "path", "mime_type", "size_bytes", "sha256")})
            for item in items
        ]

    receipt = chat_execution_receipt(run, records, files(inputs), files(artifacts))
    result["execution_receipt"] = receipt
    if receipt["missing"]:
        raise ValueError(f"incomplete execution receipt: {receipt['missing']}")
    if require_km and receipt.get("method") != "kaplan_meier/v1":
        raise ValueError("missing Kaplan-Meier method")
    # The API receipt pairs action IDs. SSE additionally links each action back to the model tool call.
    successful = {call["action_id"] for call in receipt["calls"] if call["ok"]}
    seen_calls = set()
    tool_starts = {}
    action_starts = {}
    action_ends = {}
    completed = []
    for index, event in enumerate(events):
        meta = event.get("metadata") or {}
        if event["type"] == "execution_started":
            action_starts[meta["action_id"]] = index
        elif event["type"] == "execution_completed":
            action_ends[meta["action_id"]] = index
        elif event["type"] == "artifact_created":
            if successful.isdisjoint(action_ends):
                raise ValueError("artifact published before successful execution")
        elif event["type"] in ("tool_call_started", "tool_result") and meta.get("tool_name") == "execute_code":
            call_id = meta.get("tool_call_id")
            if not isinstance(call_id, str) or not call_id.strip():
                raise ValueError("invalid execution tool call ID")
            if event["type"] == "tool_call_started":
                if call_id in seen_calls:
                    raise ValueError("duplicate execution tool call ID")
                seen_calls.add(call_id)
                tool_starts[call_id] = index
                continue
            action = meta.get("action_id")
            start = tool_starts.pop(call_id, None)
            if start is None or action not in action_starts or action not in action_ends:
                raise ValueError("unmatched execution tool call or action")
            if not start < action_starts[action] < action_ends[action] < index:
                raise ValueError("out-of-order execution")
            if type(meta.get("ok")) is not bool:
                raise ValueError("invalid execution tool result")
            completed.append((action, meta["ok"]))
    if tool_starts:
        raise ValueError("unfinished execution tool call")
    if completed != [(c["action_id"], c["ok"]) for c in receipt["calls"]]:
        raise ValueError("tool results disagree with execution receipt")


def score_events(trial, config, events, result, directory, client=None):
    """Use the same terminal events, publication receipts and numerical checks in both modes."""
    telemetry = extract_telemetry(events, ttft_s=result.get("telemetry", {}).get("ttft_s"))
    telemetry["execution_count"] = sum(e["type"] == "execution_started" for e in events)
    telemetry["tool_calls"] = sum(e["type"] == "tool_call_started" for e in events)
    result["telemetry"] = telemetry
    failure = stream_failure(events)
    if failure:
        raise ValueError(failure)
    (done,) = [e for e in events if e["type"] == "done"]
    (final,) = [e for e in events if e["type"] == "final_answer"]
    rid = done["run_id"]
    sid = result["session_id"]
    if (
        not all(isinstance(k, str) and k.strip() for k in (rid, sid))
        or events[-1] is not done
        or rid != result.get("run_id", rid)
    ):
        raise ValueError("invalid terminal run identity")
    for event in events:
        meta = event.get("metadata") or {}
        if (
            event.get("session_id") != sid
            or event.get("run_id") != rid
            or meta.get("run_id", rid) != rid
            or meta.get("session_id", sid) != sid
            or meta.get("unverified_run_id")
        ):
            raise ValueError("event identity mismatch")
    result.update(run_id=rid, answer=final["content"])
    if not isinstance(result["answer"], str) or not result["answer"].strip():
        raise ValueError("missing final answer")
    (context,) = [
        e["metadata"]["task_context"]
        for e in events
        if e["type"] == "trace" and "task_context" in e["metadata"] and e["metadata"].get("phase") == "runtime_started"
    ]
    case = trial.case
    selected = [case.target] if trial.selected else []
    disabled = [case.target] if trial.phase == "disabled" else []
    if context["selected_skill_ids"] != selected or context["disabled_builtin_skill_ids"] != disabled:
        raise ValueError("skill selection differs from scheduled trial")
    inputs = context["inputs"]
    if any(not i["id"] for i in inputs) or [(i["name"], i["path"], i["size_bytes"], i["sha256"]) for i in inputs] != (
        [(case.filename, f"uploads/{case.filename}", len(case.data.encode()), result["input_sha256"])]
        if case.data
        else []
    ):
        raise ValueError("run input differs from frozen input")
    result["evidence"] = evidence(
        events, trial, config["hashes"][trial.version], config["references"] if trial.version == "candidate" else {}
    )
    if client is None and result["answer"] != result["original"]["answer"]:
        raise ValueError("original answer mismatch")
    if case.answer:
        if result["answer"].strip() != case.answer:
            raise IncorrectAnswer("incorrect short answer")
        return
    artifacts = [e["metadata"] for e in events if e["type"] == "artifact_created"]
    if len({item["id"] for item in artifacts}) != len(artifacts):
        raise ValueError("duplicate artifact ID")
    root = f"/sessions/{quote(sid, safe='')}/artifacts"
    if client is not None:
        listing = request(client, "GET", root).json()["artifacts"]
    tables = {}
    result["outputs"] = {}
    for name in case.expected:
        matches = [a for a in artifacts if a["name"] == name]
        if len(matches) != 1:
            if client is None and result["original"].get("correct"):
                raise ValueError(f"missing or duplicate publication event for {name}")
            raise IncorrectAnswer(f"expected one {name}, got {len(matches)}")
        item = matches[0]
        if (
            not item["id"]
            or Path(item["path"]).name != name
            or not item["path"].startswith(f".artifacts/{rid}/{item['sha256']}/")
        ):
            raise ValueError(f"artifact run or hash mismatch: {name}")
        if client is None:
            raw = read_frozen(directory / name)
        else:
            (listed,) = [a for a in listing if a["name"] == name]
            if (
                any(listed[k] != item[k] for k in ("id", "path", "size_bytes", "sha256"))
                or listed.get("run_id", rid) != rid
            ):
                raise ValueError(f"artifact listing mismatch: {name}")
            raw = request(client, "GET", f"{root}/{quote(item['id'], safe='')}/content").body
            (directory / name).write_bytes(raw)
        result["outputs"][name] = digest(raw)
        if not raw or item["sha256"] != digest(raw) or item["size_bytes"] != len(raw):
            raise ValueError(f"download integrity failure {name}")
        tables[name] = raw
    if client is None and result["outputs"] != result["original"].get("outputs"):
        raise ValueError("original output digest mismatch")
    execution_receipt(events, inputs, artifacts, result, require_km=case.name == "km")
    try:
        for name, truth in case.expected.items():
            check_table(truth, tables[name], exact_integers=trial.phase == "extended")
        if case.name == "km":
            _check_km(case.data.encode(), tables["km_risk.csv"], tables["km_median_survival.csv"])
    except (ValueError, KeyError, csv.Error) as exc:
        raise IncorrectAnswer(str(exc)) from exc


def save(path: Path, payload: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    tmp.replace(path)


def attempt(trial: Trial, out: Path, config: dict) -> dict:
    directory = out / trial.key
    directory.mkdir()
    case = trial.case
    result = {
        "key": trial.key,
        "username": "eval-" + secrets.token_hex(8),
        "started": time.time(),
        "input_sha256": digest(case.data.encode()),
        "correct": False,
        "evidence": {"known": False},
    }
    save(directory / "started.json", result)
    started = time.monotonic()
    try:
        client = FusionClient(config["urls"][trial.version], config["timeout"])
        hashes = config["hashes"][trial.version]
        root, message = prepare(client, trial, result, hashes)
        save(directory / "started.json", result)
        stream_start = time.monotonic()
        ttft = None
        with (directory / "events.jsonl").open("x") as stream:

            def record(event):
                nonlocal ttft
                stream.write(json.dumps(event, ensure_ascii=False) + "\n")
                stream.flush()
                elapsed = time.monotonic() - stream_start
                if elapsed > config["timeout"]:
                    raise TimeoutError("chat timeout")
                if (
                    ttft is None
                    and event["type"] in {"assistant_delta", "assistant_message", "final_answer"}
                    and str(event.get("content") or "").strip()
                ):
                    ttft = elapsed

            events = client.stream_sse(
                "/api/v1" + root + "/messages", message, csrf=client.csrf_token(), on_event=record
            )
        result["events_sha256"] = digest((directory / "events.jsonl").read_bytes())
        result["telemetry"] = {"ttft_s": ttft}
        score_events(trial, config, events, result, directory, client)
        result["correct"] = True
    except TRIAL_ERRORS as exc:
        result["failure"] = f"{type(exc).__name__}: {exc}"[:500]
        result["invalid_trial"] = not isinstance(exc, IncorrectAnswer)
    result["elapsed_s"] = time.monotonic() - started
    save(directory / "result.json", result)
    return result


def identity_violations(trials: list[Trial], results: dict) -> dict[str, str]:
    """Each submission needs a fresh account, session and run within its deployment."""
    owners = {}
    violations = {}
    for trial in trials:
        if trial.key not in results:
            continue
        for field in ("user_id", "session_id", "run_id"):
            value = results[trial.key].get(field)
            if not isinstance(value, str) or not value.strip():
                violations.setdefault(trial.key, f"missing {field}")
                continue
            prior = owners.setdefault((trial.version, field, value), trial.key)
            if prior != trial.key:
                violations.setdefault(prior, f"reused {field}")
                violations.setdefault(trial.key, f"reused {field}")
    return violations


def complete_schedule(trials: list[Trial]) -> bool:
    # The seed changes order only. Require every slot of each requested phase exactly once.
    phases = {t.phase for t in trials}
    expected = {t.key: t for t in schedule(0, extended="extended" in phases) if t.phase in phases}
    return bool(expected) and len(trials) == len(expected) and {t.key: t for t in trials} == expected


def report(trials: list[Trial], results: dict) -> dict:
    tasks = defaultdict(dict)
    failures = {}
    pending = []
    violations = identity_violations(trials, results)
    for trial in trials:
        group = f"{trial.phase}-{trial.arm}"
        row = tasks[trial.case.name].setdefault(
            group,
            {
                "target": trial.case.target,
                "correct": 0,
                "first": None,
                "attempts": 0,
                "verified": 0,
                "correct_with_target": 0,
                "matched": 0,
                "matched_only": 0,
                "body_loaded": 0,
                "unknown": 0,
                "target_seen": 0,
            },
        )
        if trial.key not in results:
            pending.append(trial.key)
            continue
        result = results[trial.key]
        ok = result.get("correct") is True and trial.key not in violations
        if not ok:
            failures[trial.key] = result.get("failure", violations.get(trial.key, "interrupted"))
        if trial.repeat == 1:
            row["first"] = ok
        row["attempts"] += 1
        row["correct"] += ok
        ev = result.get("evidence")
        if not isinstance(ev, dict) or any(
            not isinstance(ev.get(field, []), list) for field in ("matches", "bodies", "resources")
        ):
            ev = {}
        known = ev.get("known") is True
        row["unknown"] += not known
        verified = (
            bool(trial.case.target)
            and ev.get("target_verified") is True
            and known
            and not ev.get("invalid")
            and trial.key not in violations
        )
        row["verified"] += verified
        row["correct_with_target"] += ok and verified
        row["target_seen"] += ev.get("target_seen") is True
        loaded = bool(ev.get("bodies") or ev.get("resources"))
        matched = trial.case.target in ev.get("matches", []) if trial.case.target else bool(ev.get("matches"))
        row["matched"] += matched
        row["matched_only"] += matched and not (ev.get("target_seen") if trial.case.target else loaded)
        row["body_loaded"] += loaded
        if (
            not isinstance(result.get("correct"), bool)
            or result.get("invalid_trial", bool(result.get("failure"))) is not False
            or (ok and result.get("failure"))
        ):
            violations[trial.key] = "incomplete trial or invalid evidence"
        elif not known:
            violations[trial.key] = "unknown provenance"
        elif ev.get("invalid") or any(
            not isinstance(ev.get(field, False), bool) for field in ("target_seen", "target_verified")
        ):
            violations[trial.key] = "invalid skill evidence"
        elif trial.selected and ev.get("target_verified") is not True:
            violations[trial.key] = "missing verified preload"
        elif trial.phase == "disabled" and (
            ev.get("target_seen") is not False
            or verified
            or matched
            or trial.case.target in ev.get("bodies", []) + ev.get("resources", [])
        ):
            violations[trial.key] = "disabled target found or unverified"

    groups = defaultdict(list)
    for arms in tasks.values():
        for group, row in arms.items():
            groups[group].append(row)

    gates = {"complete_schedule": complete_schedule(trials)}
    for group, rows in groups.items():
        if group.startswith("auto-"):
            for target in BASELINE:
                counts = [r["correct"] for r in rows if r["target"] == target]
                gates[f"{group}/{target}"] = len(counts) == 2 and min(counts) >= 2 and sum(counts) >= 5
            if group == "auto-candidate":
                counts = [r["correct"] for r in rows if r["target"] and r["target"] not in BASELINE]
                gates["new_tasks"] = len(counts) == 6 and min(counts) >= 2 and sum(counts) >= 15
                shared = sum(r["correct_with_target"] for r in rows if r["target"] in BASELINE)
                new = sum(r["correct_with_target"] for r in rows if r["target"] and r["target"] not in BASELINE)
                gates["auto_shared_delivery"] = shared >= 17
                gates["auto_new_delivery"] = new >= 16
        elif group in {"selected-candidate", "extended-candidate"}:
            phase = group.removesuffix("-candidate")
            expected = EXTENDED_COUNT if phase == "extended" else 7
            gates[phase] = len(rows) == expected and all(r["verified"] == 3 and r["correct"] >= 2 for r in rows)
        elif group == "disabled-candidate":
            gates["disabled"] = len(rows) == 3 and all(
                r["correct"] == 3 and not r["unknown"] and not r["target_seen"] for r in rows
            )
        elif group.startswith("rules-"):
            gates[group] = len(rows) == 3 and all(r["correct"] == r["verified"] == 3 for r in rows)
        elif group == "unrelated-candidate":
            gates["unrelated"] = (
                len(rows) == 40
                and all(r["correct"] == 1 and not r["unknown"] for r in rows)
                and sum(r["body_loaded"] for r in rows) <= 2
            )

    comparisons = {}
    for left, right in [
        ("auto-baseline", "auto-candidate"),
        ("auto-candidate", "selected-candidate"),
        ("auto-candidate", "disabled-candidate"),
        ("rules-A", "rules-B"),
    ]:
        deltas = {
            name: arms[right]["correct"] - arms[left]["correct"]
            for name, arms in tasks.items()
            if left in arms and right in arms and arms[left]["attempts"] == arms[right]["attempts"] == 3
        }
        if deltas:
            comparisons[f"{right} minus {left}"] = {
                "delta_out_of_three": deltas,
                "wins": sum(d > 0 for d in deltas.values()),
                "ties": sum(d == 0 for d in deltas.values()),
                "losses": sum(d < 0 for d in deltas.values()),
            }
    totals = {
        group: {
            key: sum(row[key] for row in rows)
            for key in (
                "attempts",
                "correct",
                "verified",
                "correct_with_target",
                "matched",
                "matched_only",
                "body_loaded",
                "unknown",
                "target_seen",
            )
        }
        for group, rows in groups.items()
    }
    for group, rows in groups.items():
        totals[group]["first_correct"] = sum(row["first"] is True for row in rows)
        totals[group]["first_attempts"] = sum(row["first"] is not None for row in rows)
    if "auto-baseline" in totals:
        for row in [totals["auto-baseline"], *groups["auto-baseline"]]:
            row["matched"] = row["matched_only"] = None
    first_regressions = sorted(
        name
        for name, arms in tasks.items()
        if arms.get("auto-baseline", {}).get("first") is True and arms.get("auto-candidate", {}).get("first") is False
    )
    if any(t.phase == "auto" for t in trials):
        paired = comparisons.get("auto-candidate minus auto-baseline", {})
        gates["auto_paired"] = len(paired.get("delta_out_of_three", {})) == 15 and paired["losses"] == 0
        baseline = totals.get("auto-baseline", {})
        candidate = totals.get("auto-candidate", {})
        gates["auto_correct"] = candidate.get("correct", 0) >= max(42, baseline.get("correct", 0))
        gates["auto_first"] = (
            baseline.get("first_attempts") == candidate.get("first_attempts") == 15 and not first_regressions
        )
    return {
        "totals": totals,
        "paired_tasks": comparisons,
        "first_regressions": first_regressions,
        "scheduled": len(trials),
        "finished": len(trials) - len(pending),
        "pending": pending,
        "by_task": tasks,
        "failures": failures,
        "violations": violations,
        "gates": gates,
        "passed": bool(gates) and not pending and not violations and all(gates.values()),
    }


def frozen_trials(trials):
    return {t.key: {**asdict(t), "input_sha256": digest(t.case.data.encode())} for t in trials}


def manifest(args) -> dict:
    trials = schedule(args.seed, extended="extended" in args.phase)
    hashes = candidate_hashes()
    if "extended" in args.phase:
        core = {case.target for case in automatic_cases() if case.target}
        if {trial.case.target for trial in trials} != hashes.keys() - core:
            raise ValueError("Extended tasks must cover precisely the remaining candidate guides")
    return {
        "urls": {"candidate": args.candidate_url, "baseline": args.baseline_url},
        "timeout": args.timeout,
        "seed": args.seed,
        "settings": args.settings,
        "hashes": {"candidate": hashes, "baseline": BASELINE},
        "references": reference_hashes(),
        "tolerance": TOLERANCE,
        "sources": {
            name: digest(Path(__file__).with_name(name).read_bytes())
            for name in (
                "eval_skills.py",
                "eval_skill_cases.py",
                "eval_domain.py",
                "smoke_dev_stack.py",
                "replay_dossier.py",
            )
        },
        "trials": frozen_trials(trials),
    }


def execute(args, config: dict) -> int:
    out = args.out_dir
    trials = schedule(args.seed, extended="extended" in args.phase)
    path = out / "manifest.json"
    if path.exists():
        if json.loads(path.read_text()) != config:
            raise ValueError("manifest changed, use a fresh --out-dir")
    else:
        if any(p.name != ".lock" for p in out.iterdir()):
            raise ValueError("nonempty output directory lacks a manifest")
        save(path, config)
    results = {}
    for trial in trials:
        directory = out / trial.key
        if not directory.exists():
            continue
        target = directory / "result.json"
        if not target.exists():
            # A lost connection/process may already have submitted the chat.
            save(target, {"key": trial.key, "correct": False, "failure": "interrupted", "evidence": {"known": False}})
        results[trial.key] = recheck(directory, trial, config)
    selected = [t for t in trials if t.phase in args.phase]
    todo = [t for t in selected if t.key not in results][: args.limit]
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        # Bound the queue as well as concurrency. An interruption leaves unsent slots available.
        pending = set()
        submitted = 0
        while pending or submitted < len(todo):
            while len(pending) < args.workers and submitted < len(todo):
                if submitted and args.interval:
                    time.sleep(args.interval)
                pending.add(pool.submit(attempt, todo[submitted], out, config))
                submitted += 1
            completed, pending = wait(pending, return_when=FIRST_COMPLETED)
            for future in completed:
                result = future.result()
                results[result["key"]] = result
                print(result["key"], result.get("failure", "graded"), flush=True)
    active = set(args.phase) | {t.phase for t in trials if t.key in results}
    return finish(out, trials, active, results)


def finish(out, trials, active, results):
    summary = report([t for t in trials if t.phase in active], results)
    save(out / "summary.json", summary)
    print(json.dumps({k: summary[k] for k in ("scheduled", "finished", "passed", "gates")}))
    return 0 if summary["passed"] else 1


def read_frozen(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"missing or unsafe frozen file {path.name}")
    return path.read_bytes()


def recheck(directory, trial, config):
    result = {"key": trial.key, "correct": False, "evidence": {"known": False}}
    try:
        raw = read_frozen(directory / "result.json")
        result["original_sha256"] = digest(raw)
        original = json.loads(raw, object_pairs_hook=_unique_object)
        json.dumps(original, allow_nan=False)
        if not isinstance(original, dict):
            raise ValueError("invalid trial result")
        result["original"] = original
        if original.get("correct") is not True:
            result["original_failure"] = str(original.get("failure") or "original failure")
        started = json.loads(read_frozen(directory / "started.json"), object_pairs_hook=_unique_object)
        if (
            original["key"] != trial.key
            or original["input_sha256"] != config["trials"][trial.key]["input_sha256"]
            or any(
                started[k] != original[k]
                for k in ("key", "username", "started", "session_id", "user_id", "input_sha256")
            )
        ):
            raise ValueError("original trial identity or input mismatch")
        for key in ("username", "user_id", "session_id", "run_id", "started", "input_sha256", "elapsed_s", "telemetry"):
            result[key] = original[key]
        raw_events = read_frozen(directory / "events.jsonl")
        result["events_sha256"] = digest(raw_events)
        if original.get("events_sha256", result["events_sha256"]) != result["events_sha256"]:
            raise ValueError("event archive digest mismatch")
        events = [json.loads(line, object_pairs_hook=_unique_object) for line in raw_events.splitlines()]
        json.dumps(events, allow_nan=False)
        score_events(trial, config, events, result, directory)
        if original["correct"] is not True or original.get("failure") or original.get("invalid_trial"):
            raise ValueError("original failure retained")
        result["correct"] = True
    except TRIAL_ERRORS as exc:
        result["failure"] = f"{type(exc).__name__}: {exc}"[:500]
        result["invalid_trial"] = not isinstance(exc, IncorrectAnswer) or result.get("original", {}).get(
            "invalid_trial", False
        )
        if result.get("original_failure"):
            result["failure"] = result["original_failure"] + " | review: " + result["failure"]
    return result


def rescore(source: Path, out: Path, phases) -> int:
    source = source.resolve(strict=True)
    out = out.resolve()
    if out.is_relative_to(source) or out.exists():
        raise ValueError("use a new review directory outside the trial archive")
    raw = read_frozen(source / "manifest.json")
    config = json.loads(raw, object_pairs_hook=_unique_object)
    trials = schedule(config["seed"], extended="extended" in phases)
    if (
        config["trials"] != frozen_trials(trials)
        or config["tolerance"] != TOLERANCE
        or config["hashes"]["baseline"] != BASELINE
    ):
        raise ValueError("frozen questions, inputs, thresholds or baseline differ")
    out.mkdir(mode=0o700, parents=True)
    save(
        out / "review.json",
        {
            "source": str(source),
            "manifest_sha256": digest(raw),
            "sources": config["sources"],
            "receipt_verifier_sha256": digest(
                (Path(__file__).resolve().parents[1] / "services/fusion_api/app/run_evidence.py").read_bytes()
            ),
            "reviewer": {
                name: digest(Path(__file__).with_name(name).read_bytes())
                for name in ("eval_skills.py", "eval_skill_cases.py", "replay_dossier.py")
            },
        },
    )
    results = {}
    active = set(phases)
    for trial in trials:
        directory = source / trial.key
        if not directory.exists():
            continue
        if directory.is_symlink():
            raise ValueError("unsafe trial directory")
        active.add(trial.phase)
        if not (directory / "result.json").exists():
            continue  # In flight or interrupted. It remains pending and prevents a pass.
        result = recheck(directory, trial, config)
        results[trial.key] = result
        (out / trial.key).mkdir()
        save(out / trial.key / "result.json", result)
    return finish(out, trials, active, results)


def selftest() -> int:
    trials = schedule(310)
    counts = Counter(t.phase for t in trials)
    if (
        counts != {"auto": 90, "selected": 21, "disabled": 9, "rules": 18, "unrelated": 40}
        or len({t.key for t in trials}) != 178
    ):
        raise ValueError("invalid trial matrix")
    extended = schedule(310, extended=True)
    if len({t.key for t in extended}) != EXTENDED_COUNT * 3:
        raise ValueError("duplicate extended trial")
    for trial in trials + extended:
        case = trial.case
        if trial.phase == "auto" and case.target and case.target in case.prompt:
            raise ValueError("automatic prompt leaks a skill id")
        if trial.phase == "extended":
            header, *rows = csv.reader(case.data.splitlines(), strict=True)
            if not rows or len(header) != len(set(header)) or any(len(row) != len(header) for row in rows):
                raise ValueError(f"Malformed input fixture: {case.name}")
        for truth in case.expected.values():
            check_table(truth, truth.encode())
            try:
                check_table(truth, truth.split("\n", 1)[0].encode())
            except ValueError:
                continue
            raise ValueError("empty result accepted")
    synthetic = {
        t.key: {
            "user_id": f"user-{t.key}",
            "session_id": f"session-{t.key}",
            "run_id": f"run-{t.key}",
            "correct": True,
            "evidence": {
                "known": True,
                "target_verified": bool(t.case.target)
                and t.phase != "disabled"
                and (t.version != "baseline" or t.case.target in BASELINE),
                "target_seen": False,
            },
        }
        for t in trials + extended
    }
    if not report(trials, synthetic)["passed"] or not report(extended, synthetic)["passed"]:
        raise ValueError("positive scoring control failed")
    failed = next(t for t in trials if t.phase == "rules")
    synthetic[failed.key]["correct"] = False
    if report(trials, synthetic)["passed"]:
        raise ValueError("A/B failure hidden by repeated trials")
    print(f"offline fixtures OK: 138 fixed + 40 unrelated + {len(extended)} extended", dict(counts))
    return 0


def endpoint(url: str) -> tuple[str, int]:
    parsed = urlsplit(url)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.path.strip("/")
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("use a dedicated HTTP(S) API origin without credentials")
    host = parsed.hostname.rstrip(".")
    if host in {"localhost", "::1", "127.0.0.1", "0.0.0.0"}:
        host = "loopback"
    return host, parsed.port or (443 if parsed.scheme == "https" else 80)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument(
        "--rescore", type=Path, metavar="SOURCE", help="offline SSE and CSV review into a new --out-dir"
    )
    parser.add_argument("--baseline-url")
    parser.add_argument("--candidate-url")
    parser.add_argument("--out-dir", type=Path)
    parser.add_argument("--phase", choices=(*PHASES, "extended"), nargs="+", default=list(PHASES[:-1]))
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--interval", type=float, default=0, help="minimum seconds between submissions")
    parser.add_argument("--limit", type=int, help="schedule at most this many fresh trials")
    parser.add_argument("--timeout", type=float, default=600)
    parser.add_argument("--seed", type=int, default=310)
    parser.add_argument(
        "--settings", default="", help="non-secret model, sampling and tool budget label frozen on resume"
    )
    args = parser.parse_args(argv)
    if "extended" in args.phase and len(args.phase) != 1:
        parser.error("use --phase extended alone in a separate trial directory")
    if args.selftest:
        return selftest()
    if args.rescore:
        if not args.out_dir or args.baseline_url or args.candidate_url or args.limit is not None:
            parser.error("--rescore requires a new --out-dir and takes no URLs or limit")
        try:
            return rescore(args.rescore, args.out_dir, args.phase)
        except TRIAL_ERRORS as exc:
            parser.error(str(exc))
    if not args.candidate_url or not args.baseline_url or not args.out_dir:
        parser.error("live trials require --baseline-url, --candidate-url and --out-dir")
    if (
        args.workers < 1
        or args.limit is not None
        and args.limit < 1
        or not math.isfinite(args.timeout)
        or args.timeout <= 0
        or not math.isfinite(args.interval)
        or args.interval < 0
    ):
        parser.error("invalid workers, limit, timeout or interval")
    try:
        if endpoint(args.candidate_url) == endpoint(args.baseline_url):
            raise ValueError("baseline and candidate require distinct API origins")
        config = manifest(args)
        args.out_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        with (args.out_dir / ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return execute(args, config)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
