"""Workstation compute telemetry and RDKit chemistry inspection routes."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException

from services.fusion_api.app.schemas import ChemInspectRequest  # noqa: TC001

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from services.fusion_api.app.deps import FusionAppDeps


def _inspect_smiles_via_executor(
    executor_client: Any,
    workspace_root: Path,
    smiles: str,
    name: str | None,
) -> dict[str, Any]:
    probe_dir = workspace_root / ".chem_studio_probe"
    probe_dir.mkdir(parents=True, exist_ok=True)
    req_file = probe_dir / f"req_{uuid4().hex[:10]}.json"
    req_file.write_text(json.dumps({"smiles": smiles, "name": name}, ensure_ascii=False), encoding="utf-8")
    code = (
        "import json, pathlib\n"
        "from services.chem_mcp import inspect_molecule\n"
        f"p = pathlib.Path({json.dumps(req_file.name)})\n"
        "payload = json.loads(p.read_text(encoding='utf-8'))\n"
        "print(json.dumps(inspect_molecule(payload['smiles'], name=payload.get('name')), ensure_ascii=False))\n"
    )
    try:
        res = executor_client.execute(
            language="python",
            code=code,
            workspace_path=str(probe_dir),
            timeout_seconds=20,
        )
    finally:
        req_file.unlink(missing_ok=True)
    if res.exit_code != 0:
        raise RuntimeError(res.stderr.strip() or "RDKit evaluation failed in executor")
    lines = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
    if not lines:
        raise RuntimeError("Empty RDKit response from executor")
    return json.loads(lines[-1])


def _empty_metrics_payload() -> dict[str, Any]:
    return {
        "available": False,
        "cpu_count": 0,
        "load_avg_1m": 0.0,
        "load_avg_5m": 0.0,
        "memory_total_bytes": 0,
        "memory_available_bytes": 0,
        "memory_used_pct": 0.0,
        "disk_total_bytes": 0,
        "disk_free_bytes": 0,
        "active_leases": 0,
        "max_concurrent_leases": 0,
        "active_sessions": 0,
        "max_sessions": 0,
        "uptime_seconds": 0.0,
    }


def build_compute_router(
    *,
    artifact_workspace_root: Path,
    executor_client_factory: Callable[[], Any],
    deps: FusionAppDeps,
) -> APIRouter:
    router = APIRouter(tags=["workstation"])

    @router.get("/api/v1/compute/metrics")
    def get_compute_metrics() -> dict[str, Any]:
        deps.current_user()
        client = executor_client_factory()
        if client is None:
            return _empty_metrics_payload()
        try:
            raw = client.get_metrics()
        except Exception:
            return _empty_metrics_payload()
        return {
            "available": True,
            "cpu_count": int(raw.get("cpu_count") or 0),
            "load_avg_1m": float(raw.get("load_avg_1m") or 0.0),
            "load_avg_5m": float(raw.get("load_avg_5m") or 0.0),
            "memory_total_bytes": int(raw.get("memory_total_bytes") or 0),
            "memory_available_bytes": int(raw.get("memory_available_bytes") or 0),
            "memory_used_pct": float(raw.get("memory_used_pct") or 0.0),
            "disk_total_bytes": int(raw.get("disk_total_bytes") or 0),
            "disk_free_bytes": int(raw.get("disk_free_bytes") or 0),
            "active_leases": int(raw.get("active_leases") or 0),
            "max_concurrent_leases": int(raw.get("max_concurrent_leases") or 0),
            "active_sessions": int(raw.get("active_sessions") or 0),
            "max_sessions": int(raw.get("max_sessions") or 0),
            "uptime_seconds": float(raw.get("uptime_seconds") or 0.0),
        }

    @router.post("/api/v1/chem/inspect")
    def inspect_chemical_smiles(payload: ChemInspectRequest) -> dict[str, Any]:
        deps.current_user()
        clean_smiles = payload.smiles.strip()
        if not clean_smiles:
            raise HTTPException(status_code=422, detail="Empty SMILES string")
        try:
            from services.chem_mcp import inspect_molecule

            return inspect_molecule(clean_smiles, name=payload.name)
        except ImportError:
            client = executor_client_factory()
            if client is None:
                raise HTTPException(
                    status_code=503,
                    detail="RDKit chemistry runtime is unavailable (no executor configured)",
                ) from None
            try:
                return _inspect_smiles_via_executor(
                    client,
                    artifact_workspace_root,
                    clean_smiles,
                    payload.name,
                )
            except Exception as exc:
                raise HTTPException(status_code=502, detail=f"RDKit evaluation failed: {exc}") from exc

    return router
