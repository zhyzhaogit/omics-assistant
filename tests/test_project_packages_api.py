from __future__ import annotations

import hashlib
import io
import json
import sqlite3
import zipfile
from typing import TYPE_CHECKING, Any
from urllib.error import HTTPError, URLError

import pytest
from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from services.fusion_api.app.db.base import FUSION_SCHEMA_VERSION
from services.fusion_api.app.db.migrations import migrate_database_file
from services.fusion_api.app.db.schema import apply_schema_v3, apply_schema_v4, create_schema_v2
from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import ChatSession, PlanApprovalRecord, RunRecord
from services.fusion_api.app.plan_sync import _apply_plan_event
from services.fusion_api.app.run_evidence import build_run_dossier
from services.fusion_api.app.runtime_provenance import normalize_runtime_provenance
from services.fusion_api.app.storage import SQLiteFusionStorage

if TYPE_CHECKING:
    from pathlib import Path


class _FakeExecutorClient:
    def __init__(self, *, base_url: str = "http://executor:8010") -> None:
        self.base_url = base_url
        self.calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []
        self.error: Exception | None = None

    def list_project_packages(self, env_id: str) -> dict[str, Any]:
        self.calls.append(("list", (env_id,), {}))
        if self.error is not None:
            raise self.error
        return {
            "env_id": env_id,
            "python": {
                "packages": [{"name": "humanize", "version": "4.11.0", "requested": True}],
                "requested": ["humanize"],
                "ready": True,
                "generation": 1,
            },
            "r": {"packages": [], "requested": [], "ready": False, "generation": 0},
            "disk_bytes": 12345,
            "disk_limit_bytes": 2147483648,
            "updated_at": "2026-12-22T00:00:00+00:00",
        }

    def install_project_packages(
        self,
        env_id: str,
        *,
        ecosystem: str,
        packages: list[str],
        source: str | None = None,
        timeout_seconds: int = 300,
    ) -> dict[str, Any]:
        self.calls.append(
            (
                "install",
                (env_id,),
                {
                    "ecosystem": ecosystem,
                    "packages": packages,
                    "source": source,
                    "timeout_seconds": timeout_seconds,
                },
            )
        )
        if self.error is not None:
            raise self.error
        return {
            "env_id": env_id,
            "ecosystem": ecosystem,
            "ok": True,
            "exit_code": 0,
            "timed_out": False,
            "error": None,
            "requested": packages,
            "installed": [{"name": pkg, "version": "1.0.0", "requested": True} for pkg in packages],
            "stdout": "ok",
            "stderr": "",
            "duration_seconds": 1.2,
            "workers_recycled": 1,
            "disk_bytes": 20480,
        }

    def reset_project_packages(self, env_id: str, *, ecosystem: str = "all") -> dict[str, Any]:
        self.calls.append(("reset", (env_id,), {"ecosystem": ecosystem}))
        if self.error is not None:
            raise self.error
        return {
            "env_id": env_id,
            "ecosystem": ecosystem,
            "cleared": True,
            "workers_recycled": 1,
        }


def _http_error(
    status: int, body: dict[str, Any] | None = None, *, url: str = "http://executor:8010/envs/p/packages"
) -> HTTPError:
    payload = json.dumps(body).encode("utf-8") if body is not None else b""
    return HTTPError(url=url, code=status, msg="error", hdrs=None, fp=io.BytesIO(payload))


def _csrf(client: TestClient) -> str:
    resp = client.get("/api/v1/auth/csrf")
    assert resp.status_code == 200
    return resp.json()["csrf_token"]


def _register_and_login(client: TestClient, username: str, email: str, password: str) -> str:
    csrf = _csrf(client)
    reg = client.post(
        "/api/v1/auth/register",
        json={"username": username, "email": email, "password": password, "display_name": username},
        headers={"X-CSRF-Token": csrf},
    )
    assert reg.status_code in {200, 201}, reg.text
    return _csrf(client)


def _setup_local_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BIOMNI_AUTH_MODE", "local")
    monkeypatch.setenv("BIOMNI_ALLOW_REGISTER", "true")
    monkeypatch.setenv("BIOMNI_LOCAL_USERNAME", "alice")
    monkeypatch.setenv("BIOMNI_LOCAL_EMAIL", "alice@example.org")
    monkeypatch.setenv("BIOMNI_LOCAL_PASSWORD", "alice secret password 123")


def test_project_packages_owner_isolation_and_csrf(monkeypatch: pytest.MonkeyPatch) -> None:
    _setup_local_auth(monkeypatch)
    fake_exec = _FakeExecutorClient()
    app = create_app(executor_client_factory=lambda: fake_exec)

    alice = TestClient(app)
    alice_csrf = _csrf(alice)
    assert (
        alice.post(
            "/api/v1/auth/login",
            json={"username": "alice", "password": "alice secret password 123"},
            headers={"X-CSRF-Token": alice_csrf},
        ).status_code
        == 200
    )
    alice_csrf = _csrf(alice)
    proj_resp = alice.post(
        "/api/v1/projects",
        json={"project_id": "proj-alice", "title": "Alice Project"},
        headers={"X-CSRF-Token": alice_csrf},
    )
    assert proj_resp.status_code == 201

    # GET does not require CSRF
    get_resp = alice.get("/api/v1/projects/proj-alice/packages")
    assert get_resp.status_code == 200
    assert get_resp.json()["env_id"] == "proj-alice"

    # POST and DELETE require CSRF
    no_csrf_post = alice.post(
        "/api/v1/projects/proj-alice/packages",
        json={"ecosystem": "python", "packages": ["humanize"]},
    )
    assert no_csrf_post.status_code == 403
    no_csrf_delete = alice.delete("/api/v1/projects/proj-alice/packages?ecosystem=all")
    assert no_csrf_delete.status_code == 403

    # Valid CSRF POST and DELETE forward cleanly
    post_resp = alice.post(
        "/api/v1/projects/proj-alice/packages",
        json={"ecosystem": "python", "packages": ["humanize>=4.0"], "source": "pypi", "timeout_seconds": 120},
        headers={"X-CSRF-Token": alice_csrf},
    )
    assert post_resp.status_code == 200
    assert post_resp.json()["ok"] is True
    assert fake_exec.calls[-1] == (
        "install",
        ("proj-alice",),
        {"ecosystem": "python", "packages": ["humanize>=4.0"], "source": "pypi", "timeout_seconds": 120},
    )

    del_resp = alice.delete(
        "/api/v1/projects/proj-alice/packages?ecosystem=r",
        headers={"X-CSRF-Token": alice_csrf},
    )
    assert del_resp.status_code == 200
    assert del_resp.json()["cleared"] is True
    assert fake_exec.calls[-1] == ("reset", ("proj-alice",), {"ecosystem": "r"})

    # Cross-user isolation: Bob gets 404 on GET, POST, DELETE
    bob = TestClient(app)
    bob_csrf = _register_and_login(bob, "bob", "bob@example.org", "BobSecretPassword456!")
    assert bob.get("/api/v1/projects/proj-alice/packages").status_code == 404
    assert (
        bob.post(
            "/api/v1/projects/proj-alice/packages",
            json={"ecosystem": "python", "packages": ["humanize"]},
            headers={"X-CSRF-Token": bob_csrf},
        ).status_code
        == 404
    )
    assert (
        bob.delete(
            "/api/v1/projects/proj-alice/packages?ecosystem=all",
            headers={"X-CSRF-Token": bob_csrf},
        ).status_code
        == 404
    )


@pytest.mark.parametrize(
    ("payload"),
    [
        {"ecosystem": "python", "packages": []},
        {"ecosystem": "python", "packages": [f"pkg{i}" for i in range(21)]},
        {"ecosystem": "python", "packages": ["-e"]},
        {"ecosystem": "python", "packages": ["--index-url=https://evil.example/simple"]},
        {"ecosystem": "python", "packages": ["https://evil.example/a.whl"]},
        {"ecosystem": "python", "packages": ["git+https://github.com/org/repo.git"]},
        {"ecosystem": "python", "packages": ["file:///tmp/evil"]},
        {"ecosystem": "python", "packages": ["../evil"]},
        {"ecosystem": "python", "packages": ["foo/bar"]},
        {"ecosystem": "python", "packages": ["numpy; rm -rf /"]},
        {"ecosystem": "python", "packages": ["numpy pandas"]},
        {"ecosystem": "python", "packages": ["humanize\n"]},
        {"ecosystem": "python", "packages": ["humanize"], "source": "cran"},
        {"ecosystem": "r", "packages": ["-f"]},
        {"ecosystem": "r", "packages": ["owner/repo"]},
        {"ecosystem": "r", "packages": ["DESeq2>=1.0"]},
        {"ecosystem": "r", "packages": ["123pkg"]},
        {"ecosystem": "r", "packages": ["pkg;system('id')"]},
        {"ecosystem": "r", "packages": ["DESeq2"], "source": "pypi"},
        {"ecosystem": "python", "packages": ["humanize"], "timeout_seconds": 10},
        {"ecosystem": "python", "packages": ["humanize"], "timeout_seconds": 999},
    ],
)
def test_project_packages_validation_rejects_bad_specs(payload: dict[str, Any]) -> None:
    fake_exec = _FakeExecutorClient()
    client = TestClient(create_app(executor_client_factory=lambda: fake_exec))
    assert client.post("/api/v1/projects", json={"project_id": "proj-val", "title": "Val"}).status_code == 201

    resp = client.post("/api/v1/projects/proj-val/packages", json=payload)
    assert resp.status_code == 422
    assert fake_exec.calls == []


def test_project_packages_accepts_valid_specs_and_validates_delete_ecosystem() -> None:
    fake_exec = _FakeExecutorClient()
    client = TestClient(create_app(executor_client_factory=lambda: fake_exec))
    assert client.post("/api/v1/projects", json={"project_id": "proj-ok", "title": "OK"}).status_code == 201

    py_resp = client.post(
        "/api/v1/projects/proj-ok/packages",
        json={"ecosystem": "python", "packages": ["pandas[excel]>=2.0,<3.0", "scikit-learn==1.5.0", "humanize~=4.11"]},
    )
    assert py_resp.status_code == 200

    r_resp = client.post(
        "/api/v1/projects/proj-ok/packages",
        json={"ecosystem": "r", "packages": ["DESeq2", "data.table"], "source": "bioconductor"},
    )
    assert r_resp.status_code == 200

    bad_del = client.delete("/api/v1/projects/proj-ok/packages?ecosystem=perl")
    assert bad_del.status_code == 422


def test_project_packages_upstream_error_mapping_hides_internal_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BIOMNI_EXECUTOR_URL", raising=False)
    fake_exec = _FakeExecutorClient(base_url="http://executor:8010")
    client = TestClient(create_app(executor_client_factory=lambda: fake_exec))
    assert client.post("/api/v1/projects", json={"project_id": "proj-err", "title": "Err"}).status_code == 201

    for upstream_code, expected_status in [(409, 409), (422, 422), (507, 507), (503, 503), (500, 502)]:
        fake_exec.error = _http_error(
            upstream_code,
            {"detail": "Failure reaching http://executor:8010/internal/secret"},
        )
        resp = client.post(
            "/api/v1/projects/proj-err/packages",
            json={"ecosystem": "python", "packages": ["humanize"]},
        )
        assert resp.status_code == expected_status
        assert "executor:8010" not in resp.text
        assert "http://" not in resp.text

    fake_exec.error = URLError("Connection refused to http://executor:8010")
    resp = client.get("/api/v1/projects/proj-err/packages")
    assert resp.status_code == 503
    assert "executor:8010" not in resp.text

    unconfigured = TestClient(create_app(executor_client_factory=lambda: None))
    assert unconfigured.post("/api/v1/projects", json={"project_id": "proj-none", "title": "None"}).status_code == 201
    resp_unconf = unconfigured.get("/api/v1/projects/proj-none/packages")
    assert resp_unconf.status_code == 503
    assert "executor:8010" not in resp_unconf.text


def test_sqlite_v3_to_v4_migration_and_approval_metadata_roundtrip(tmp_path: Path) -> None:
    db_path = tmp_path / "fusion_v3.sqlite3"
    conn = sqlite3.connect(str(db_path))
    create_schema_v2(conn)
    # Recreate v3 plan_approvals table without metadata column
    conn.execute("DROP TABLE plan_approvals")
    conn.execute(
        """
        CREATE TABLE plan_approvals (
            approval_id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            run_id TEXT NOT NULL,
            plan_id TEXT,
            status TEXT NOT NULL,
            summary TEXT NOT NULL,
            steps TEXT NOT NULL,
            reason TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            decided_at TEXT
        )
        """
    )
    apply_schema_v3(conn)
    conn.execute(
        """
        INSERT INTO sessions(id, project_id, owner_user_id, created_at, updated_at)
        VALUES ('sess-v3', 'biomni-general-biology', 'user-local-dev', '2026-01-01', '2026-01-01')
        """
    )
    conn.execute(
        """
        INSERT INTO plan_approvals(
            approval_id, session_id, run_id, plan_id, status, summary, steps, reason, created_at, updated_at, decided_at
        )
        VALUES ('apr-legacy', 'sess-v3', 'run-v3', 'plan-v3', 'pending', 'Legacy plan', '[]', NULL, '2026-01-01', '2026-01-01', NULL)
        """
    )
    conn.execute("PRAGMA user_version = 3")
    conn.commit()
    conn.close()

    res = migrate_database_file(db_path)
    assert res["version"] == FUSION_SCHEMA_VERSION == 7
    assert res["applied"] == [
        "v4_plan_approval_metadata",
        "v5_step2_workbench_features",
        "v6_run_durability_heartbeat_and_checkpoints",
        "v7_message_run_ownership",
    ]

    # apply_schema_v4 is idempotent
    with sqlite3.connect(str(db_path)) as check_conn:
        apply_schema_v4(check_conn)
        cols = {row[1] for row in check_conn.execute("PRAGMA table_info(plan_approvals)").fetchall()}
        assert "metadata" in cols

    storage = SQLiteFusionStorage(str(db_path))
    legacy = storage.get_plan_approval("sess-v3")
    assert legacy is not None
    assert legacy.metadata == {}
    assert legacy.to_dict()["approval_kind"] == "plan"
    assert legacy.to_dict()["package_request"] is None

    # Save & roundtrip package_install approval via plan_sync and SQLite restart
    pkg_req = {
        "ecosystem": "r",
        "packages": ["pheatmap"],
        "source": "cran",
        "reason": "Need heatmap visualization",
        "env_id": "proj-heat",
    }
    _apply_plan_event(
        storage,
        "sess-v3",
        AgentEvent(
            type="enter_plan_mode",
            session_id="sess-v3",
            run_id="run-pkg",
            content="Install pheatmap?",
            metadata={
                "approval_id": "apr-pkg-1",
                "approval_kind": "package_install",
                "package_request": pkg_req,
                "steps": [],
            },
            timestamp="2026-01-02T00:00:00+00:00",
        ),
    )

    reopened = SQLiteFusionStorage(str(db_path))
    pending = reopened.get_plan_approval("sess-v3")
    assert pending is not None
    assert pending.to_dict()["approval_kind"] == "package_install"
    assert pending.to_dict()["package_request"] == pkg_req

    decided = reopened.decide_plan_approval("sess-v3", "apr-pkg-1", status="approved")
    assert decided is not None
    assert decided.to_dict()["approval_kind"] == "package_install"
    assert decided.to_dict()["package_request"] == pkg_req


def test_runs_task_context_env_id_and_package_reject_default_reason() -> None:
    captured_contexts: list[dict[str, Any]] = []

    class _CapturingRuntime:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id, "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, files=None, task_context=None, **_kwargs):
            captured_contexts.append(dict(task_context or {}))
            yield AgentEvent(type="final_answer", session_id=session_id, content="ok")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    app = create_app(runtime_client_factory=_CapturingRuntime)
    client = TestClient(app)
    storage = app.state.storage
    assert client.post("/api/v1/projects", json={"project_id": "proj-env-ctx", "title": "Env Ctx"}).status_code == 201
    assert (
        client.post(
            "/api/v1/sessions",
            json={"session_id": "sess-env-ctx", "project_id": "proj-env-ctx"},
        ).status_code
        == 200
    )

    resp = client.post("/api/v1/sessions/sess-env-ctx/messages", json={"message": "hello"})
    assert resp.status_code == 200
    assert captured_contexts[0]["project_id"] == "proj-env-ctx"
    assert captured_contexts[0]["env_id"] == "proj-env-ctx"

    # Reject default message for package_install approval
    storage.save_session(ChatSession(id="sess-pkg-rej", project_id="proj-env-ctx"))
    storage.create_run(RunRecord(id="run-pkg-rej", session_id="sess-pkg-rej", status="awaiting_approval"))
    storage.save_plan_approval(
        PlanApprovalRecord(
            approval_id="apr-pkg-rej",
            session_id="sess-pkg-rej",
            run_id="run-pkg-rej",
            status="pending",
            summary="Install humanize",
            metadata={
                "approval_kind": "package_install",
                "package_request": {"ecosystem": "python", "packages": ["humanize"]},
            },
        )
    )
    rej_resp = client.post(
        "/api/v1/sessions/sess-pkg-rej/runs/run-pkg-rej/plan-approval",
        json={"approval_id": "apr-pkg-rej", "action": "reject"},
    )
    assert rej_resp.status_code == 200
    assert rej_resp.json()["run"]["status"] == "cancelled"
    assert rej_resp.json()["run"]["error_summary"] == "Package installation rejected by user."
    assert rej_resp.json()["approval"]["approval_kind"] == "package_install"


def test_runtime_provenance_preserves_sanitized_project_env_and_dossier_environment_lock(tmp_path: Path) -> None:
    raw = {
        "schema_version": 1,
        "retrieval": {"status": "known", "skills": []},
        "environment": {
            "python": "3.11.13",
            "model": {"provider": "OpenAI", "model": "gpt-4o"},
            "dependencies": {"biomni": "0.1.0"},
            "execution_environments": {
                "executor": {
                    "status": "known",
                    "digest": "sha256:" + "a" * 64,
                    "source": "operator_inventory",
                    "captured_at": "2026-12-22T00:00:00Z",
                    "live_verified": False,
                    "name": "local/biomni-executor:latest",
                }
            },
        },
        "project_env": {
            "env_id": "proj-lock",
            "python": {
                "packages": [{"name": "humanize", "version": "4.11.0", "requested": True, "api_key": "must-drop"}],
                "requested": ["humanize"],
                "ready": True,
                "generation": 2,
            },
            "r": {
                "packages": [{"name": "pheatmap", "version": "1.0.12", "requested": True}],
                "requested": ["pheatmap"],
                "ready": True,
                "generation": 1,
            },
            "disk_bytes": 512000,
            "disk_limit_bytes": 2147483648,
            "updated_at": "2026-12-22T00:01:00Z",
            "secret_token": "must-not-appear",
        },
    }
    normalized = normalize_runtime_provenance(raw, run_id="run-lock")
    assert normalized is not None
    assert "must-drop" not in json.dumps(normalized)
    assert "must-not-appear" not in json.dumps(normalized)
    assert normalized["project_env"]["env_id"] == "proj-lock"
    assert normalized["project_env"]["python"]["generation"] == 2
    assert normalized["project_env"]["r"]["packages"] == [{"name": "pheatmap", "version": "1.0.12", "requested": True}]

    without_env = dict(raw)
    without_env.pop("project_env")
    normalized_no_env = normalize_runtime_provenance(without_env, run_id="run-no-env")
    assert normalized_no_env is not None
    assert "project_env" not in normalized_no_env

    run = RunRecord(
        id="run-lock",
        session_id="sess-lock",
        status="completed",
        metadata={
            "governance": {
                "contract": {"contrast": ["treated", "control"]},
                "artifacts": [],
                "report": {
                    "report_id": "report-lock",
                    "run_id": "run-lock",
                    "session_id": "sess-lock",
                    "title": "Lockfile Test",
                    "abstract": "Abstract",
                    "markdown_content": "# Lockfile Test\n",
                    "signoff": None,
                    "generated_at": "2026-12-22T00:00:00Z",
                },
            },
            "provenance": normalized,
        },
    )
    zip_bytes = build_run_dossier(run, tmp_path)
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        assert "environment_lock.json" in zf.namelist()
        lock_bytes = zf.read("environment_lock.json")
        lock = json.loads(lock_bytes.decode("utf-8"))
        assert lock["run_id"] == "run-lock"
        assert lock["session_id"] == "sess-lock"
        assert lock["project_id"] == "proj-lock"
        assert lock["runtime"]["python"] == "3.11.13"
        assert lock["image"]["executor"]["name"] == "local/biomni-executor:latest"
        assert lock["project_env"]["python"]["generation"] == 2
        assert lock["project_env"]["r"]["requested"] == ["pheatmap"]

        metadata = json.loads(zf.read("METADATA.json").decode("utf-8"))
        included_paths = {item["path"]: item for item in metadata["files_included"]}
        expected_sha = hashlib.sha256(lock_bytes).hexdigest()
        assert included_paths["environment_lock.json"]["sha256"] == expected_sha
        assert included_paths["environment_lock.json"]["size_bytes"] == len(lock_bytes)

        checksum_lines = zf.read("CHECKSUMS.sha256").decode("utf-8").splitlines()
        checksum_map = {line.split("  ", 1)[1]: line.split("  ", 1)[0] for line in checksum_lines if line.strip()}
        assert checksum_map["environment_lock.json"] == expected_sha
