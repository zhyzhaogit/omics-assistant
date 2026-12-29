"""Exercise the chat receipt via upload, normal messages, governance and ZIP export."""

import json
import subprocess
import sys
from hashlib import sha256
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent, enter_plan_mode
from scripts import replay_dossier
from services.executor.app.main import create_app as create_executor
from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import EventRecord, RunRecord
from services.fusion_api.app.run_evidence import build_run_dossier, chat_execution_receipt, report_for_run

COHORT = b"patient,group,time_months,event\na,A,1,1\nb,A,1,1\nc,A,1,0\nd,A,2,1\ne,B,1,0\nf,B,3,0\n"
RISK = b"group,time_months,at_risk,events,censored,survival\nA,1,4,2,1,0.5\nA,2,1,1,0,0\nB,1,2,0,1,1\nB,3,1,0,1,1\n"
MEDIANS = b"group,median_survival_months\nA,1\nB,\n"
CODE = """\
# PRIVATE
import csv
from pathlib import Path

rows = list(csv.DictReader(Path("uploads/cohort.csv").read_text().splitlines()))
with open("km_risk.csv", "w") as risk, open("km_median_survival.csv", "w") as medians:
    print("group,time_months,at_risk,events,censored,survival", file=risk)
    print("group,median_survival_months", file=medians)
    for group in sorted({r["group"] for r in rows}):
        sample = [(int(r["time_months"]), int(r["event"])) for r in rows if r["group"] == group]
        survival = 1
        median = ""
        for t in sorted({time for time, _ in sample}):
            n = sum(time >= t for time, _ in sample)
            events = sample.count((t, 1))
            survival *= 1 - events / n
            if survival <= 0.5 and median == "":
                median = t
            print(group, t, n, events, sample.count((t, 0)), survival, sep=",", file=risk)
        print(group, median, sep=",", file=medians)
Path("script.py").write_text("open('executed', 'w').close()")
"""


@pytest.fixture
def chat(tmp_path, request):
    workspace = tmp_path / "study"
    options = dict(getattr(request, "param", {}))
    stages = options.pop("stages", None)

    class Runtime:
        def create_session(self, *, workspace_path, session_id):
            return {"session_id": session_id, "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, run_id, **kwargs):
            skill = {
                "id": "custom:demo",
                "name": "Demo",
                "content_sha256": sha256(b"PRIVATE").hexdigest(),
                "source_status": "custom",
                "content": "PRIVATE",
                "document_path": "PRIVATE",
                "source": {"author": "PRIVATE"},
            }
            public = {
                "id": "survival-analysis-clinical",
                "name": "Survival",
                "delivery": "read",
                "content_sha256": sha256(b"guide").hexdigest(),
                "source_status": "known",
                "source": {"version": "1.0.0", "author": "Omics Assistant", "extra": "PRIVATE"},
                "license": {"declaration": "Apache-2.0", "note": "PRIVATE"},
                "document_path": "clinical/survival-analysis-clinical/SKILL.md",
            }
            yield AgentEvent(
                type="trace",
                session_id=session_id,
                metadata={
                    "phase": "runtime_provenance",
                    "provenance": {
                        "schema_version": 1,
                        "retrieval": {
                            "status": "known",
                            "skills": [skill, public],
                            "omitted": [{**skill, "id": "custom:skipped", "delivery": "omitted"}],
                            "searches": [{"tool_call_id": "lookup", "ids": [public["id"]], "query": "PRIVATE"}],
                        },
                        "environment": {"python": sys.version.split()[0]},
                        **({"project_env": {"python": {"generation": 1}}} if stages is not None else {}),
                    },
                },
            )
            if stages is not None:
                yield enter_plan_mode(
                    summary="Check tables",
                    steps=[{"id": "one", "title": "Check totals"}],
                    approval_id="PRIVATE",
                    session_id=session_id,
                )
                yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})
                return
            yield from self.calculate(session_id, run_id)

        def resume_run(self, session_id, run_id, **kwargs):
            for stage in stages:
                yield AgentEvent(
                    type="trace",
                    session_id=session_id,
                    metadata={
                        "phase": "runtime_provenance",
                        "provenance": {
                            "schema_version": 1,
                            "retrieval": {"status": "known", "skills": []},
                            **stage,
                        },
                    },
                )
            yield from self.calculate(session_id, run_id)

        def calculate(self, session_id, run_id):
            response = executor.post(
                "/execute/stream",
                json={
                    "run_id": run_id,
                    "session_key": session_id,
                    "language": "python",
                    "code": options.get("code", CODE),
                    "workspace_path": str(workspace),
                },
            )
            response.raise_for_status()
            for line in response.text.splitlines():
                if line.startswith("data: "):
                    event = json.loads(line[6:])
                    event["metadata"]["action_id"] = "action-1"
                    if event["type"] == "execution_completed":
                        event["metadata"].update({k: v for k, v in options.items() if k != "code"})
                    yield AgentEvent(session_id=session_id, **event)
            yield AgentEvent(type="final_answer", session_id=session_id, content="Recorded tables.")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    app = create_app(runtime_client_factory=Runtime, workspace_root=str(tmp_path))
    client = TestClient(app)
    base = "/api/v1/sessions/study"
    assert client.post("/api/v1/sessions", json={"session_id": "study"}).is_success
    assert client.post(f"{base}/files/upload", params={"filename": "cohort.csv"}, content=COHORT).is_success
    with TestClient(create_executor(workspace_root=str(tmp_path))) as executor:
        response = client.post(f"{base}/messages", json={"message": "按组核对中位生存期和风险集"})
        assert response.is_success, response.text
        if stages is not None:
            pending = app.state.storage.list_runs("study")[-1]
            assert pending.status == "awaiting_approval"
            url = f"{base}/runs/{pending.id}"
            decision = client.post(f"{url}/plan-approval", json={"approval_id": "PRIVATE", "action": "approve"})
            assert decision.is_success, decision.text
            assert "event: done" in client.get(f"{url}/stream").text
    run = app.state.storage.list_runs("study")[-1]
    assert run.status == "completed", run.error_summary
    response = client.get(f"{base}/export-dossier", params={"run_id": run.id})
    assert response.is_success, response.text
    path = tmp_path / "chat.zip"
    path.write_bytes(response.content)
    return run, workspace, path


def test_chat_receipt_and_isolated_replay(chat, tmp_path):
    run, _, path = chat
    assert report_for_run(run)["offline_verification_scope"] == "kaplan_meier/v1"
    assert "offline_verification_scope" not in run.frozen_report()
    receipt = run.metadata["governance"]["chat_execution"]
    assert receipt["session_id"] == "study" and receipt["run_id"] == run.id
    assert receipt["calls"][0]["ok"] is True
    assert receipt["calls"][0]["environment"] == f"Python {sys.version.split()[0]}"
    assert receipt["calls"][0]["code_sha256"] == sha256(CODE.encode()).hexdigest()
    assert receipt["skills"][0] == {"id": "custom:demo", "content_sha256": sha256(b"PRIVATE").hexdigest()}
    with ZipFile(path) as archive:
        metadata = json.loads(archive.read("METADATA.json"))
        assert metadata["reproducibility"] == {
            "status": "complete",
            "source": "chat",
            "missing": [],
            "replay_status": "ready",
            "replay_scope": "kaplan_meier/v1",
        }
        archived = metadata["governance"]["chat_execution"]
        public = archived["skills"][1]
        assert public["source"] == {"version": "1.0.0", "author": "Omics Assistant"}
        assert public["license"] == {"declaration": "Apache-2.0"}
        assert public["document_path"] == "clinical/survival-analysis-clinical/SKILL.md"
        assert archived["searches"] == [{"tool_call_id": "lookup", "ids": [public["id"]]}]
        assert [skill["id"] for skill in archived["omitted"]] == ["custom:skipped"]
        report = archive.read("REPORT.md").decode()
        assert report == run.frozen_report()["markdown_content"]
        assert "Kaplan–Meier" in run.frozen_report()["abstract"]
        assert "已归档的生存统计表" in report
        assert "No analysis result table" not in report and "No result table" not in report
        assert "样本数**: 6" in report and "'A': 4" in report and "'B': 2" in report
        assert "双引擎" not in report and "dual_engine_consensus" not in report
        for term in (
            "kaplan_meier/v1",
            "km_risk.csv",
            "km_median_survival.csv",
            "模型拟合",
            public["id"],
            "1.0.0",
            sha256(CODE.encode()).hexdigest(),
            "NOT_RUN",
        ):
            assert term in report
        assert "Kaplan–Meier" in archive.read("REPORT.html").decode()
        assert archive.read("inputs/cohort.csv") == COHORT
        assert any(name.endswith("/script.py") for name in archive.namelist())
        assert all(b"PRIVATE" not in archive.read(name) for name in archive.namelist())
    process = subprocess.run(
        [sys.executable, "-I", replay_dossier.__file__, str(path)], cwd=tmp_path, capture_output=True, timeout=10
    )
    assert json.loads(process.stdout) == {
        "status": "verified",
        "scope": "kaplan_meier/v1",
        "verified": ["km_risk.csv", "km_median_survival.csv"],
        "not_checked": ["baseline", "model_fit", "generating_code"],
    }
    assert process.returncode == 0
    assert not (tmp_path / "executed").exists()


@pytest.mark.parametrize(
    ("name", "wrong"),
    [
        ("km_risk.csv", RISK.replace(b"4,2,1", b"3,2,1")),
        ("km_risk.csv", RISK.replace(b"4,2,1", b"0_4,2,1")),
        ("km_risk.csv", RISK.replace(b"0.5", b"0.4")),
        ("km_risk.csv", RISK.replace(b"0.5", b"0.5_0")),
        ("km_risk.csv", RISK.replace(b"B,3,1,0,1,1\n", b"")),
        ("km_median_survival.csv", MEDIANS.replace(b"B,", b"B,3")),
        ("km_median_survival.csv", MEDIANS.replace(b"A,1", b"A,2")),
        ("km_median_survival.csv", MEDIANS.replace(b"A,1", b"A,0_1")),
    ],
)
def test_rehashed_wrong_tables_fail(chat, name, wrong):
    run, workspace, path = chat
    governance = run.metadata["governance"]
    digest = sha256(wrong).hexdigest()
    governance["manifest"]["file_hashes"][name] = digest
    target = f".artifacts/{run.id}/{digest}/{name}"
    (workspace / target).parent.mkdir()
    (workspace / target).write_bytes(wrong)
    for records in (governance["artifacts"], governance["chat_execution"]["outputs"]):
        record = next(item for item in records if item["path"].endswith("/" + name))
        record.update(path=target, size_bytes=len(wrong), sha256=digest)
    path.write_bytes(build_run_dossier(run, workspace))
    replay_dossier._read_archive(path)
    assert replay_dossier.replay_dossier(path) == {"status": "failed"}


def test_missing_cohort_is_incomplete(chat):
    run, workspace, path = chat
    (workspace / "uploads/cohort.csv").unlink()
    path.write_bytes(build_run_dossier(run, workspace))
    with ZipFile(path) as archive:
        assert json.loads(archive.read("METADATA.json"))["reproducibility"]["replay_status"] == "incomplete"
    assert replay_dossier.replay_dossier(path) == {"status": "incomplete"}


@pytest.mark.parametrize(
    "chat",
    [
        {"code": CODE + 'Path("km_risk.csv").write_bytes(b"")'},
        {"code": CODE + 'Path("km_median_survival.csv").write_bytes(b"")'},
        {
            "code": CODE
            + 'Path("other").mkdir()\nPath("other/km_risk.csv").write_bytes(Path("km_risk.csv").read_bytes())'
        },
    ],
    indirect=True,
)
def test_required_km_tables_are_unique_and_nonempty(chat):
    run, workspace, path = chat
    receipt = run.metadata["governance"]["chat_execution"]
    assert set(receipt["missing"]) & {"km_risk.csv", "km_median_survival.csv"}
    # A stale completeness flag must not make the export ready.
    receipt["missing"] = []
    path.write_bytes(build_run_dossier(run, workspace))
    files, metadata = replay_dossier._read_archive(path)
    assert metadata["reproducibility"]["replay_status"] == "incomplete"
    metadata["reproducibility"].update(status="complete", replay_status="ready", missing=[])
    _repack(path, files, metadata)
    assert replay_dossier.replay_dossier(path) == {"status": "incomplete"}


@pytest.mark.parametrize("field", ["action_id", "environment", "language", "code_sha256", "ok", "calls", "parameters"])
def test_incomplete_call_or_parameters_do_not_break_export(chat, field):
    run, workspace, path = chat
    receipt = run.metadata["governance"]["chat_execution"]
    if field in ("calls", "parameters"):
        del receipt[field]
    else:
        del receipt["calls"][0][field]
    path.write_bytes(build_run_dossier(run, workspace))
    _, metadata = replay_dossier._read_archive(path)
    evidence = metadata["reproducibility"]
    assert evidence["status"] == evidence["replay_status"] == "incomplete"
    assert evidence["missing"]
    assert replay_dossier.replay_dossier(path) == {"status": "incomplete"}


@pytest.mark.parametrize(
    "chat",
    [
        {
            "stages": [
                {
                    "environment": {"python": "3.11.14", "prompt": "PRIVATE", "dependencies": {"token": "PRIVATE"}},
                    "project_env": {
                        "python": {
                            "generation": 2,
                            "packages": [{"name": "demo", "version": "1.0", "body": "PRIVATE"}],
                            "requested": ["demo==1.0", "file:///PRIVATE"],
                        }
                    },
                    "custom_content": "PRIVATE",
                }
            ]
        }
    ],
    indirect=True,
)
def test_resumed_environment_is_frozen_in_order(chat):
    run, _, path = chat
    files, metadata = replay_dossier._read_archive(path)
    assert run.metadata["provenance"]["project_env"]["python"]["generation"] == 1
    lock = json.loads(files["environment_lock.json"])
    assert lock["project_env"]["python"]["generation"] == 1
    stages = lock["environment_stages"]
    assert [stage["project_env"]["python"]["generation"] for stage in stages] == [1, 2]
    assert [stage["resumed"] for stage in stages] == [False, True]
    assert stages[0]["sequence"] < stages[1]["sequence"]
    assert stages[1]["runtime"]["python"] == "3.11.14"
    assert stages[1]["project_env"]["python"]["packages"] == [{"name": "demo", "version": "1.0", "requested": False}]
    assert stages[1]["project_env"]["python"]["requested"] == ["demo==1.0"]
    assert metadata["governance"]["chat_execution"]["environment_stages"] == stages
    with ZipFile(path) as archive:
        assert all(b"PRIVATE" not in archive.read(name) for name in archive.namelist())
    assert replay_dossier.replay_dossier(path)["status"] == "verified"
    metadata["governance"]["chat_execution"]["environment_stages"].pop()
    _repack(path, files, metadata)
    assert replay_dossier.replay_dossier(path) == {"status": "failed"}


@pytest.mark.parametrize(
    "chat", [{"stages": []}, {"stages": [{}]}, {"stages": [{"environment": {"python": "3.11.14"}}]}], indirect=True
)
def test_missing_resumed_environment_is_incomplete(chat):
    _, _, path = chat
    files, metadata = replay_dossier._read_archive(path)
    stages = json.loads(files["environment_lock.json"])["environment_stages"]
    assert len(stages) == 2 and stages[1]["resumed"] and stages[1]["missing"]
    assert "environment_stages" in metadata["reproducibility"]["missing"]
    assert replay_dossier.replay_dossier(path) == {"status": "incomplete"}


def test_foreign_and_unverified_traces_cannot_supply_an_environment():
    run = RunRecord(id="run", session_id="study")
    snapshot = {"run_id": run.id, "schema_version": 1, "environment": {"python": "3.11.14"}}
    meta = {"phase": "runtime_provenance", "provenance": snapshot}

    def trace(session_id="study", run_id="run", **overrides):
        event = AgentEvent(type="trace", session_id=session_id, run_id=run_id, metadata={**meta, **overrides})
        return EventRecord.from_event(session_id, run_id, event)

    events = [
        trace(session_id="foreign"),
        trace(run_id="foreign"),
        trace(provenance={**snapshot, "run_id": "foreign"}),
        trace(provenance={**snapshot, "session_id": "foreign"}),
        trace(unverified_run_id=True),
        trace(phase="runtime_started"),
    ]
    receipt = chat_execution_receipt(run, events, [], [])
    assert receipt["environment_stages"] == []
    assert "environment_stages" in receipt["missing"]


@pytest.mark.parametrize("chat", [{"code": "open('summary.csv', 'w').write('n\\n6\\n')"}], indirect=True)
def test_generic_chat_discloses_unsupported_replay(chat):
    run, _, path = chat
    assert report_for_run(run)["offline_verification_scope"] is None
    files, metadata = replay_dossier._read_archive(path)
    evidence = metadata["reproducibility"]
    assert evidence["status"] == "complete" and evidence["replay_status"] == "unsupported"
    assert set(evidence["replay_missing"]) == {"verifier", "input_files", "parameters"}
    assert not any(name.startswith("inputs/") for name in files)
    assert "尚未支持" in files["REPORT.md"].decode()
    assert "样本数**: 0" not in files["REPORT.md"].decode()
    assert replay_dossier.replay_dossier(path) == {"status": "unsupported"}


@pytest.mark.parametrize("conflict", ["registration", "manifest", "admission", "output", "language"])
def test_rehashed_conflicting_snapshots_fail(chat, conflict):
    run, workspace, path = chat
    context = run.metadata["input_context"]
    governance = run.metadata["governance"]
    receipt = governance["chat_execution"]
    if conflict == "language":
        receipt["calls"][0]["language"] = "r"
    elif conflict == "output":
        governance["manifest"]["file_hashes"]["km_risk.csv"] = "0" * 64
    else:
        changed = COHORT.replace(b"a,A", b"z,A")
        (workspace / "uploads/cohort.csv").write_bytes(changed)
        digest = sha256(changed).hexdigest()
        context["inputs"][0]["sha256"] = receipt["inputs"][0]["sha256"] = digest
        if conflict != "registration":
            context["available_inputs"][0]["sha256"] = digest
        if conflict != "manifest":
            governance["manifest"]["file_hashes"]["cohort.csv"] = digest
        if conflict != "admission":
            context["manifest"]["file_hashes"]["cohort.csv"] = digest
    path.write_bytes(build_run_dossier(run, workspace))
    replay_dossier._read_archive(path)
    assert replay_dossier.replay_dossier(path) == {"status": "failed"}


@pytest.mark.parametrize("chat", [{"code_sha256": "0" * 64}, {"environment": ""}], indirect=True)
def test_mismatched_completion_is_incomplete(chat):
    run, _, path = chat
    assert "execution_completed" in run.metadata["governance"]["chat_execution"]["missing"]
    assert replay_dossier.replay_dossier(path) == {"status": "incomplete"}


@pytest.mark.parametrize("change", [{"action_id": "foreign"}, {"failed": True}, {"error_code": "code_error"}])
def test_corrupted_historical_completion_cannot_establish_success(change):
    run = RunRecord(id="run", session_id="study")
    metadata = {
        "run_id": run.id,
        "action_id": "action",
        "language": "python",
        "environment": "Python 3.11.13",
        "code_sha256": sha256(CODE.encode()).hexdigest(),
    }
    completed = {**metadata, "ok": True, "exit_code": 0, "cancelled": False, "timed_out": False, **change}
    records = [
        EventRecord.from_event(run.session_id, run.id, event)
        for event in (
            AgentEvent(type="execution_started", content=CODE, metadata=metadata),
            AgentEvent(type="execution_completed", metadata=completed),
        )
    ]
    receipt = chat_execution_receipt(run, records, [], [])
    assert "successful_execution" in receipt["missing"]
    if "action_id" in change:
        assert "execution_completed" in receipt["missing"]


def test_zero_time_and_six_decimal_survival():
    replay_dossier._check_km(
        b"patient,group,time_months,event\np1,A,0,1\np2,A,0,0\np3,A,1,1\n",
        b"group,time_months,at_risk,events,censored,survival\nA,0,3,1,1,0.666667\nA,1,1,1,0,0\n",
        b"group,median_survival_months\nA,1\n",
    )


def test_six_decimal_half_unit_boundary():
    source = b"patient,group,time_months,event\n" + b"".join(f"p{i},A,1,{int(i < 125)}\n".encode() for i in range(128))
    risk = b"group,time_months,at_risk,events,censored,survival\nA,1,128,125,3,0.023438\n"
    medians = b"group,median_survival_months\nA,1\n"
    replay_dossier._check_km(source, risk, medians)
    with pytest.raises(ValueError, match="risk table mismatch"):
        replay_dossier._check_km(source, risk.replace(b"0.023438", b"0.023439"), medians)


@pytest.mark.parametrize("bad", [b"a,A,0,1", b"x,A,nan,1", b"x,A,-1,1", b"x,A,1,2", b"x,,1,1"])
def test_invalid_cohort_fails(bad):
    with pytest.raises(ValueError):
        replay_dossier._check_km(COHORT + bad + b"\n", RISK, MEDIANS)


def test_changed_cohort_rejected(chat):
    run, workspace, _ = chat
    (workspace / "uploads/cohort.csv").write_bytes(COHORT.replace(b"a,A", b"a,B"))
    with pytest.raises(ValueError, match="hash"):
        build_run_dossier(run, workspace)


@pytest.mark.parametrize("field", ["session_id", "run_id", "inputs", "outputs"])
def test_chat_receipt_substitution_rejected(chat, field):
    run, workspace, _ = chat
    run.metadata["governance"]["chat_execution"][field] = "foreign"
    with pytest.raises(ValueError, match="chat execution"):
        build_run_dossier(run, workspace)


def test_unknown_chat_method(chat):
    run, workspace, path = chat
    run.metadata["governance"]["chat_execution"]["method"] = "unknown"
    path.write_bytes(build_run_dossier(run, workspace))
    assert replay_dossier.replay_dossier(path) == {"status": "unsupported"}


def _repack(path, files, metadata):
    files["METADATA.json"] = json.dumps(metadata).encode()
    files["CHECKSUMS.sha256"] = "".join(
        f"{sha256(data).hexdigest()}  {name}\n" for name, data in sorted(files.items())
    ).encode()
    with ZipFile(path, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)


@pytest.mark.parametrize("field", ["action_id", "inputs", "outputs", "missing", "replay_missing", "environment_stages"])
def test_replay_rechecks_incomplete_evidence(chat, field):
    run, workspace, path = chat
    governance = run.metadata["governance"]
    receipt = governance["chat_execution"]
    if field == "action_id":
        receipt["calls"][0]["action_id"] = "  "
    elif field == "inputs":
        context = run.metadata["input_context"]
        receipt["inputs"][0]["id"] = context["inputs"][0]["id"] = context["available_inputs"][0]["id"] = None
    elif field == "outputs":
        receipt["outputs"][0]["id"] = governance["artifacts"][0]["id"] = ""
    elif field == "missing":
        receipt["missing"] = None
    elif field == "environment_stages":
        receipt["environment_stages"][0]["missing"] = ["runtime"]
    path.write_bytes(build_run_dossier(run, workspace))
    files, metadata = replay_dossier._read_archive(path)
    evidence = metadata["reproducibility"]
    if field == "replay_missing":
        evidence["replay_missing"] = ["input_files"]
    else:
        assert evidence["replay_status"] == "incomplete"
        evidence.update(status="complete", replay_status="ready", missing=[])
    _repack(path, files, metadata)
    assert replay_dossier.replay_dossier(path) == {"status": "incomplete"}


def test_older_chat_dossier_without_replay_fields(chat):
    run, workspace, path = chat
    del run.metadata["governance"]["chat_execution"]["environment_stages"]
    path.write_bytes(build_run_dossier(run, workspace))
    files, metadata = replay_dossier._read_archive(path)
    assert "environment_stages" not in json.loads(files["environment_lock.json"])
    metadata["reproducibility"] = {"source": "chat", "status": "complete", "missing": []}
    receipt = metadata["governance"]["chat_execution"]
    del receipt["omitted"], receipt["searches"]
    del metadata["input_context"]["available_inputs"]
    metadata["governance"]["manifest"] = None
    _repack(path, files, metadata)
    assert replay_dossier.replay_dossier(path)["status"] == "verified"
