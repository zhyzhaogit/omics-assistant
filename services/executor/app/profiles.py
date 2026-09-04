from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass


Which = Callable[[str], str | None]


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
            packages=("base", "stats", "utils", "graphics", "grDevices"),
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
