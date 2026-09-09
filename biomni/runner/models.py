"""Unified Runner models for pluggable execution backends (Docker, Local, Singularity, HPC)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(slots=True)
class JobSpec:
    """Specification of an execution job independent of the execution backend."""

    code: str
    job_id: str = field(default_factory=lambda: f"job-{uuid.uuid4().hex[:12]}")
    language: str = "python"
    image: str = "local/biomni-executor:latest"
    command: list[str] | None = None
    workspace_dir: str | Path | None = None
    input_mounts: dict[str, str] = field(default_factory=dict)  # host_path -> container_path (read-only)
    output_mounts: dict[str, str] = field(default_factory=dict)  # host_path -> container_path (read-write)
    env: dict[str, str] = field(default_factory=dict)
    cpu_limit: float | None = None
    memory_limit: str | None = None  # e.g., '128m', '1g'
    timeout_seconds: int = 60
    network_enabled: bool = False
    user: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> None:
        """Validate job specification parameters."""
        if not self.code and not self.command:
            raise ValueError("JobSpec requires non-empty code or command")
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if self.cpu_limit is not None and self.cpu_limit <= 0:
            raise ValueError("cpu_limit must be positive")


@dataclass(slots=True)
class ExecutionProvenance:
    """Audit and provenance metadata recorded for an execution run."""

    runner_backend: str
    started_at: str
    finished_at: str
    duration_seconds: float
    exit_code: int
    image: str | None = None
    image_id: str | None = None
    host_info: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "runner_backend": self.runner_backend,
            "image": self.image,
            "image_id": self.image_id,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "duration_seconds": self.duration_seconds,
            "exit_code": self.exit_code,
            "host_info": self.host_info,
        }


@dataclass(slots=True)
class JobResult:
    """Canonical result of an executed job."""

    job_id: str
    exit_code: int
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False
    oom_killed: bool = False
    duration_seconds: float = 0.0
    provenance: ExecutionProvenance | None = None
    error_type: str | None = None  # 'timeout', 'oom', 'execution_error', 'runner_error', 'permission_error'
    error_message: str | None = None

    @property
    def success(self) -> bool:
        return self.exit_code == 0 and not self.timed_out and not self.oom_killed

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "exit_code": self.exit_code,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "timed_out": self.timed_out,
            "oom_killed": self.oom_killed,
            "duration_seconds": self.duration_seconds,
            "provenance": self.provenance.to_dict() if self.provenance else None,
            "error_type": self.error_type,
            "error_message": self.error_message,
            "success": self.success,
        }
