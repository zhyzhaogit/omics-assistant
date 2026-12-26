"""Externalized protocol catalog, demo cohort seeds, and static executor scripts."""

from __future__ import annotations

from pathlib import Path

from services.fusion_api.app.protocol_catalog.catalog import PROTOCOL_CATALOG
from services.fusion_api.app.protocol_catalog.demo_cohorts import seed_demo_cohort

_SCRIPTS_DIR = Path(__file__).resolve().parent / "scripts"

_PROTOCOL_STAGE_FILES: dict[str, tuple[tuple[str, str], ...]] = {
    "dual_engine_consensus_deg": (
        ("python", "dual_engine_deg_stage1.py"),
        ("r", "dual_engine_deg_stage2.R"),
        ("python", "dual_engine_deg_stage3.py"),
    ),
    "scanpy_scrna_qc_annotation": (
        ("python", "scrna_qc_stage1.py"),
        ("python", "scrna_qc_stage2.py"),
    ),
    "clinical_survival_cox_km": (
        ("python", "clinical_survival_stage1.py"),
        ("python", "clinical_survival_stage2.py"),
    ),
    "target_chembl_rdkit_screening": (
        ("python", "chem_screening_stage1.py"),
        ("python", "chem_screening_stage2.py"),
    ),
}


def stage_scripts(protocol_id: str) -> list[tuple[str, str]]:
    """Return ``[(language, code), ...]`` loaded from ``protocol_catalog/scripts/``."""
    specs = _PROTOCOL_STAGE_FILES.get(protocol_id)
    if specs is None:
        raise KeyError(protocol_id)
    stages = []
    for lang, filename in specs:
        code = (_SCRIPTS_DIR / filename).read_text(encoding="utf-8")
        if filename in {"dual_engine_deg_stage1.py", "scrna_qc_stage1.py"}:
            code = (_SCRIPTS_DIR / "count_inputs.py").read_text(encoding="utf-8") + "\n" + code
        if lang == "python":
            # Record versions in the process that used the project environment.
            code += "\n" + (_SCRIPTS_DIR / "runtime_versions.py").read_text(encoding="utf-8")
        stages.append((lang, code))
    return stages


__all__ = ["PROTOCOL_CATALOG", "seed_demo_cohort", "stage_scripts"]
