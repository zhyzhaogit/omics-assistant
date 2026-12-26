"""Phase 1 tests: Study Hub overview, pre-flight validation gates, search disambiguation, and theme modes."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient

from services.fusion_api.app.main import create_app

if TYPE_CHECKING:
    from pathlib import Path


class StubRuntimeClient:
    def create_session(self, *, workspace_path: str | None = None, session_id: str | None = None) -> dict[str, str]:
        return {"session_id": session_id or "sess-stub", "workspace_path": workspace_path or ""}


class StubExecutorClient:
    def list_project_packages(self, project_id: str) -> dict[str, object]:
        return {
            "env_id": project_id,
            "python": {
                "packages": [{"name": "pydeseq2", "version": "0.5.0"}],
                "requested": ["pydeseq2"],
                "ready": True,
                "generation": 1,
            },
            "r": {
                "packages": [{"name": "DESeq2", "version": "1.42.0"}, {"name": "edgeR", "version": "4.0.0"}],
                "requested": ["DESeq2"],
                "ready": True,
                "generation": 1,
            },
            "disk_bytes": 1024,
            "disk_limit_bytes": 2147483648,
        }


def _make_client(tmp_path: Path, storage_kind: str = "sqlite") -> TestClient:
    kwargs: dict[str, object] = {
        "workspace_root": str(tmp_path / "ws"),
        "runtime_client_factory": StubRuntimeClient,
        "executor_client_factory": StubExecutorClient,
    }
    if storage_kind == "sqlite":
        kwargs["storage_path"] = str(tmp_path / "fusion.sqlite3")
    return TestClient(create_app(**kwargs))


@pytest.mark.parametrize("storage_kind", ["memory", "sqlite"])
def test_project_overview_and_study_preflight_end_to_end(tmp_path: Path, storage_kind: str) -> None:
    client = _make_client(tmp_path, storage_kind)

    projects = client.get("/api/v1/projects").json()["projects"]
    proj_id = projects[0]["id"]

    # Upload count matrix and sample metadata to Project Shared Drive
    counts_csv = (
        b"gene,S1,S2,S3,S4,S5,S6\n"
        b"CRISP3,120,145,132,12,18,15\n"
        b"ARG1,10,14,12,210,195,230\n"
        b"TP53,450,470,460,440,455,465\n"
    )
    meta_csv = (
        b"sample,condition,donor,batch\n"
        b"S1,treated,D1,B1\n"
        b"S2,treated,D2,B1\n"
        b"S3,treated,D3,B2\n"
        b"S4,control,D1,B1\n"
        b"S5,control,D2,B2\n"
        b"S6,control,D3,B2\n"
    )

    matrix_file = client.post(
        f"/api/v1/projects/{proj_id}/files/upload?filename=counts.csv&category=uploads&overwrite=true",
        content=counts_csv,
        headers={"Content-Type": "text/csv"},
    ).json()
    meta_file = client.post(
        f"/api/v1/projects/{proj_id}/files/upload?filename=metadata.csv&category=uploads&overwrite=true",
        content=meta_csv,
        headers={"Content-Type": "text/csv"},
    ).json()

    # Record and approve a project memory
    mem = client.post(
        f"/api/v1/projects/{proj_id}/memories",
        json={"statement": "Donor pairing explains ~30% variance in airway cohort.", "memory_type": "semantic"},
    ).json()["memory"]
    client.post(f"/api/v1/memories/{mem['memory_id']}/approve", json={"generalizable": False})

    overview = client.get(f"/api/v1/projects/{proj_id}/overview")
    assert overview.status_code == 200
    ov = overview.json()
    assert ov["shared_files_count"] == 2
    assert ov["upload_files_count"] == 2
    assert ov["locked_packages_count"] == 3
    assert ov["approved_memories_count"] == 1

    # Initial column discovery preflight
    inspect_res = client.post(
        f"/api/v1/projects/{proj_id}/study-preflight",
        json={
            "modality": "bulk_rna_seq",
            "matrix_project_file_id": matrix_file["id"],
            "metadata_project_file_id": meta_file["id"],
        },
    )
    assert inspect_res.status_code == 200
    inspected = inspect_res.json()
    assert inspected["feature_count"] == 3
    assert inspected["sample_count"] == 6
    assert inspected["matched_samples"] == 6
    assert inspected["suggested_condition_col"] == "condition"
    assert inspected["column_levels"]["condition"] == {"treated": 3, "control": 3}

    # Full governed preflight with paired donor
    valid_res = client.post(
        f"/api/v1/projects/{proj_id}/study-preflight",
        json={
            "modality": "bulk_rna_seq",
            "primary_question": "Dexamethasone response in paired donors",
            "matrix_project_file_id": matrix_file["id"],
            "metadata_project_file_id": meta_file["id"],
            "condition_col": "condition",
            "contrast": ["treated", "control"],
            "subject_col": "donor",
            "batch_col": "batch",
        },
    )
    assert valid_res.status_code == 200
    valid_body = valid_res.json()
    assert valid_body["ready_to_launch"] is True
    assert valid_body["has_hard_fail"] is False
    assert valid_body["contract_preview"]["contrast"] == ["treated", "control"]

    # Reject identical matrix and metadata file IDs
    same_res = client.post(
        f"/api/v1/projects/{proj_id}/study-preflight",
        json={
            "modality": "bulk_rna_seq",
            "matrix_project_file_id": matrix_file["id"],
            "metadata_project_file_id": matrix_file["id"],
        },
    )
    assert same_res.status_code == 422


def test_study_preflight_catches_confounded_batch_and_proteomics_missingness(tmp_path: Path) -> None:
    client = _make_client(tmp_path, "sqlite")
    proj_id = client.get("/api/v1/projects").json()["projects"][0]["id"]

    # Confounded batch metadata + non-integer RNA counts -> HARD_FAIL
    float_counts = b"gene,S1,S2,S3,S4\nG1,12.5,14.2,1.1,2.3\nG2,9.0,8.0,40.0,42.0\n"
    confounded_meta = b"sample,condition,batch\nS1,treated,B1\nS2,treated,B1\nS3,control,B2\nS4,control,B2\n"
    f_mat = client.post(
        f"/api/v1/projects/{proj_id}/files/upload?filename=float_counts.csv&overwrite=true",
        content=float_counts,
        headers={"Content-Type": "text/csv"},
    ).json()
    f_meta = client.post(
        f"/api/v1/projects/{proj_id}/files/upload?filename=confounded_meta.csv&overwrite=true",
        content=confounded_meta,
        headers={"Content-Type": "text/csv"},
    ).json()

    blocked = client.post(
        f"/api/v1/projects/{proj_id}/study-preflight",
        json={
            "modality": "bulk_rna_seq",
            "matrix_project_file_id": f_mat["id"],
            "metadata_project_file_id": f_meta["id"],
            "condition_col": "condition",
            "contrast": ["treated", "control"],
            "batch_col": "batch",
        },
    ).json()
    assert blocked["has_hard_fail"] is True
    assert blocked["ready_to_launch"] is False
    failed_names = {c["check_name"] for c in blocked["checks"] if not c["passed"]}
    assert "integer_counts_check" in failed_names

    # Proteomics matrix with >30% missingness -> WARN (not HARD_FAIL when batch is balanced)
    prot_mat = b"protein,S1,S2,S3,S4\nP1,12.5,,,2.3\nP2,,8.4,,42.0\nP3,5.2,5.8,9.1,9.4\n"
    bal_meta = b"sample,condition\nS1,case\nS2,case\nS3,ctrl\nS4,ctrl\n"
    pm = client.post(
        f"/api/v1/projects/{proj_id}/files/upload?filename=proteomics.csv&overwrite=true",
        content=prot_mat,
        headers={"Content-Type": "text/csv"},
    ).json()
    bm = client.post(
        f"/api/v1/projects/{proj_id}/files/upload?filename=prot_meta.csv&overwrite=true",
        content=bal_meta,
        headers={"Content-Type": "text/csv"},
    ).json()
    prot_res = client.post(
        f"/api/v1/projects/{proj_id}/study-preflight",
        json={
            "modality": "proteomics",
            "matrix_project_file_id": pm["id"],
            "metadata_project_file_id": bm["id"],
            "condition_col": "condition",
            "contrast": ["case", "ctrl"],
        },
    ).json()
    assert prot_res["has_hard_fail"] is False
    assert prot_res["ready_to_launch"] is True
    assert prot_res["warning_count"] >= 1


@pytest.mark.parametrize("storage_kind", ["memory", "sqlite"])
def test_search_file_subtitles_distinguish_project_drive_and_task_files(tmp_path: Path, storage_kind: str) -> None:
    client = _make_client(tmp_path, storage_kind)
    proj = client.post("/api/v1/projects", json={"title": "Spatial Lung Study"}).json()
    proj_id = proj["id"]
    sess = client.post("/api/v1/sessions", json={"project_id": proj_id}).json()
    client.patch(f"/api/v1/sessions/{sess['id']}", json={"title": "Cohort QC Task"})

    client.post(
        f"/api/v1/projects/{proj_id}/files/upload?filename=shared_panel.csv&overwrite=true",
        content=b"gene,val\nA,1\n",
        headers={"Content-Type": "text/csv"},
    )
    client.post(
        f"/api/v1/sessions/{sess['id']}/files/upload?filename=task_panel.csv&overwrite=true",
        content=b"gene,val\nB,2\n",
        headers={"Content-Type": "text/csv"},
    )

    results = client.get("/api/v1/search?q=panel.csv&scope=file").json()["results"]
    by_kind = {r["file_kind"]: r for r in results}
    assert by_kind["project_file"]["context_title"] == "Spatial Lung Study"
    assert by_kind["project_file"]["subtitle"] == "uploads/shared_panel.csv"
    assert by_kind["file"]["context_title"] == "Cohort QC Task"
