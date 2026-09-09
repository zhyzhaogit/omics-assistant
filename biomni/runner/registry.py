"""Registry and factory for pluggable execution backends."""

from __future__ import annotations

from typing import Type

from biomni.runner.base import Runner
from biomni.runner.docker_runner import DockerRunner
from biomni.runner.local_runner import LocalRunner

_RUNNER_REGISTRY: dict[str, Type[Runner]] = {
    "docker": DockerRunner,
    "local": LocalRunner,
}


def register_runner(backend_name: str, runner_cls: Type[Runner]) -> None:
    """Register a new execution runner backend (e.g. 'singularity', 'slurm')."""
    _RUNNER_REGISTRY[backend_name.lower()] = runner_cls


def get_runner(backend: str = "docker", **kwargs) -> Runner:
    """Instantiate and return a runner by backend name.
    
    Falls back to LocalRunner if Docker is requested but unavailable.
    """
    backend_key = backend.lower()
    runner_cls = _RUNNER_REGISTRY.get(backend_key)
    if not runner_cls:
        raise ValueError(
            f"Unknown runner backend '{backend}'. Available backends: {list(_RUNNER_REGISTRY.keys())}"
        )

    runner = runner_cls(**kwargs)
    if not runner.is_available() and backend_key == "docker":
        # Fallback for local development or CI if docker is missing
        return LocalRunner()
    return runner
