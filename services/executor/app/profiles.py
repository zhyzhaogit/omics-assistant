from __future__ import annotations

import functools
import os
import subprocess
from collections.abc import Callable
from dataclasses import dataclass

Which = Callable[[str], str | None]

_BASE_R_PACKAGES: tuple[str, ...] = ("base", "stats", "utils", "graphics", "grDevices")
_KEY_OMICS_R_PACKAGES: tuple[str, ...] = (
    "BiocManager",
    "ComplexHeatmap",
    "DESeq2",
    "GenomicRanges",
    "Matrix",
    "Seurat",
    "SingleCellExperiment",
    "SummarizedExperiment",
    "clusterProfiler",
    "data.table",
    "dplyr",
    "edgeR",
    "ggplot2",
    "ggrepel",
    "jsonlite",
    "limma",
    "org.Hs.eg.db",
    "patchwork",
    "pheatmap",
    "survival",
    "survminer",
    "tidyr",
)


@functools.lru_cache(maxsize=4)
def detect_installed_r_packages(rscript: str) -> tuple[str, ...]:
    """Probe installed base and key omics R packages once per Rscript binary."""
    probe = "cat(paste(sort(unique(rownames(installed.packages()))), collapse='\\n'))"
    try:
        completed = subprocess.run(  # nosec: administrator-installed Rscript probe
            [rscript, "--vanilla", "-e", probe],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return _BASE_R_PACKAGES
    if completed.returncode != 0:
        return _BASE_R_PACKAGES
    installed = {line.strip() for line in completed.stdout.splitlines() if line.strip()}
    if not installed:
        return _BASE_R_PACKAGES
    base = [pkg for pkg in _BASE_R_PACKAGES if pkg in installed] or list(_BASE_R_PACKAGES)
    extras = sorted(pkg for pkg in _KEY_OMICS_R_PACKAGES if pkg in installed and pkg not in base)
    return (*base, *extras)


@dataclass(frozen=True, slots=True)
class ExecutionProfile:
    id: str
    language: str
    available: bool
    description: str
    packages: tuple[str, ...] = ()
    default: bool = True
    reason: str | None = None
    runner_url: str | None = None

    def public_dict(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "id": self.id,
            "language": self.language,
            "available": self.available,
            "description": self.description,
            "packages": list(self.packages),
            "default": self.default,
        }
        if self.reason:
            payload["reason"] = self.reason
        return payload


def build_execution_profiles(*, which: Which) -> list[ExecutionProfile]:
    bash = which("bash")
    rscript = which("Rscript")
    r_base_runner_url = os.environ.get("BIOMNI_EXECUTOR_PROFILE_R_BASE_URL", "").strip() or None
    r_base_available = rscript is not None or r_base_runner_url is not None
    r_base_reason = None if r_base_available else "Rscript not found and no r-base runner configured"
    r_packages = detect_installed_r_packages(rscript) if rscript is not None else _BASE_R_PACKAGES
    return [
        ExecutionProfile(
            id="python-general",
            language="python",
            available=True,
            description="General Python execution environment",
        ),
        ExecutionProfile(
            id="bash-general",
            language="bash",
            available=bash is not None,
            description="General Bash execution environment",
            reason=None if bash else "bash not found",
        ),
        ExecutionProfile(
            id="r-base",
            language="r",
            available=r_base_available,
            description="Standalone base R execution environment",
            packages=r_packages,
            reason=r_base_reason,
            runner_url=r_base_runner_url if rscript is None else None,
        ),
    ]


def default_profile_id_for_language(language: str) -> str:
    defaults = {
        "python": "python-general",
        "bash": "bash-general",
        "r": "r-base",
    }
    return defaults.get(language, language)
