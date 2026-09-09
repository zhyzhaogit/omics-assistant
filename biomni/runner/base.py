"""Abstract base class for all execution backends (Docker, Local, Singularity, Slurm)."""

from __future__ import annotations

from abc import ABC, abstractmethod

from biomni.runner.models import JobResult, JobSpec


class Runner(ABC):
    """Unified execution runner interface.
    
    Subclasses implement specific container or HPC job orchestration engines.
    """

    @property
    @abstractmethod
    def backend_name(self) -> str:
        """Name of the execution backend (e.g., 'docker', 'local', 'singularity', 'slurm')."""
        ...

    @abstractmethod
    def is_available(self) -> bool:
        """Check whether this runner backend is operational on the current system."""
        ...

    @abstractmethod
    def run(self, spec: JobSpec) -> JobResult:
        """Execute a job according to its JobSpec and return the structured JobResult."""
        ...

    def validate_spec(self, spec: JobSpec) -> None:
        """Validate the JobSpec before executing."""
        spec.validate()
