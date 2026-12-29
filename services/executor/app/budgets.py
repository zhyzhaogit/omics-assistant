"""Process-local executor admission and disk preflight protection."""

from __future__ import annotations

import math
import os
import re
import threading
from typing import TYPE_CHECKING

from fastapi import HTTPException

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


DEFAULT_MAX_CONCURRENT = 2
DEFAULT_MIN_FREE_DISK_BYTES = 256 * 1024 * 1024


def configured_nonnegative_int(name: str, explicit: int | None, default: int, *, positive: bool = False) -> int:
    value: object = explicit if explicit is not None else os.environ.get(name, default)
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be an integer") from exc
    minimum = 1 if positive else 0
    if parsed < minimum:
        qualifier = "positive" if positive else "non-negative"
        raise ValueError(f"{name} must be a {qualifier} integer")
    return parsed


def validate_service_resource_environment() -> None:
    cpu = os.environ.get("BIOMNI_EXECUTOR_CPUS")
    if cpu is not None:
        try:
            cpu_value = float(cpu)
        except ValueError as exc:
            raise ValueError("BIOMNI_EXECUTOR_CPUS must be a positive number") from exc
        if not math.isfinite(cpu_value) or cpu_value <= 0:
            raise ValueError("BIOMNI_EXECUTOR_CPUS must be a positive number")

    memory = os.environ.get("BIOMNI_EXECUTOR_MEMORY_LIMIT")
    if memory is not None:
        match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)([bkmg]i?b?)?", memory, flags=re.IGNORECASE)
        if not match or float(match.group(1)) <= 0:
            raise ValueError("BIOMNI_EXECUTOR_MEMORY_LIMIT must be a positive byte value")

    if "BIOMNI_EXECUTOR_PIDS_LIMIT" in os.environ:
        configured_nonnegative_int("BIOMNI_EXECUTOR_PIDS_LIMIT", None, 0, positive=True)


class ExecutionLease:
    def __init__(self, budget: ExecutionBudget, run_id: str | None) -> None:
        self._budget = budget
        self.run_id = run_id
        self._released = False

    def release(self) -> None:
        self._budget.release(self)


class ExecutionBudget:
    """Fail-fast, process-local admission; deliberately not a persistent queue."""

    def __init__(
        self,
        max_concurrent: int,
        min_free_disk_bytes: int,
        disk_usage: Callable[[Path], object],
    ) -> None:
        self.max_concurrent = max_concurrent
        self.min_free_disk_bytes = min_free_disk_bytes
        self._disk_usage = disk_usage
        self._active: set[ExecutionLease] = set()
        self._by_run_id: dict[str, set[ExecutionLease]] = {}
        self._lock = threading.Lock()

    @property
    def active_count(self) -> int:
        with self._lock:
            return len(self._active)

    def acquire(self, workspace: Path, run_id: str | None) -> ExecutionLease:
        if self._disk_usage(workspace).free < self.min_free_disk_bytes:
            raise HTTPException(
                status_code=503,
                headers={"X-Executor-Admission": "disk"},
                detail=(
                    "Insufficient free workspace disk for execution preflight; this check is not a per-task hard quota"
                ),
            )
        with self._lock:
            if len(self._active) >= self.max_concurrent:
                raise HTTPException(
                    status_code=503,
                    headers={"X-Executor-Admission": "busy"},
                    detail="Executor concurrency limit reached; execution was not queued",
                )
            lease = ExecutionLease(self, run_id)
            self._active.add(lease)
            if run_id:
                self._by_run_id.setdefault(run_id, set()).add(lease)
            return lease

    def release(self, lease: ExecutionLease) -> None:
        with self._lock:
            if lease._released:
                return
            lease._released = True
            self._active.discard(lease)
            if lease.run_id:
                leases = self._by_run_id.get(lease.run_id)
                if leases:
                    leases.discard(lease)
                    if not leases:
                        self._by_run_id.pop(lease.run_id, None)

    def confirm_terminated(self, run_id: str) -> None:
        with self._lock:
            leases = list(self._by_run_id.get(run_id, ()))
        for lease in leases:
            lease.release()
