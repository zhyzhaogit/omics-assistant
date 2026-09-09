"""Capability models for BioMesh v2.0 governed scientific execution."""

from __future__ import annotations

import enum
import uuid
from dataclasses import dataclass, field
from typing import Any

from biomni.runner.models import ExecutionProvenance


class CapabilityStatus(str, enum.Enum):
    """Capability lifecycle state according to BioMesh v2.0."""

    DISCOVERED = "discovered"
    EXPERIMENTAL = "experimental"
    SANDBOX_TESTED = "sandbox_tested"
    BENCHMARK_PASSED = "benchmark_passed"
    HUMAN_REVIEWED = "human_reviewed"
    VALIDATED = "validated"
    PRODUCTION = "production"
    DEPRECATED = "deprecated"


@dataclass(slots=True)
class ResourceProfile:
    """Resource constraints for capability execution."""

    cpu_limit: float | None = 2.0
    memory_limit: str | None = "2g"
    timeout_seconds: int = 180

    def to_dict(self) -> dict[str, Any]:
        return {
            "cpu_limit": self.cpu_limit,
            "memory_limit": self.memory_limit,
            "timeout_seconds": self.timeout_seconds,
        }


@dataclass(slots=True)
class Capability:
    """Formal definition of a scientific analysis capability."""

    capability_id: str
    version: str
    status: CapabilityStatus
    domain: str
    operation: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    scientific_requirements: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    invalid_when: list[str] = field(default_factory=list)
    tool: str = ""
    tool_version: str = ""
    container: str = "local/biomni-executor:latest"
    container_digest: str | None = None
    reference_dependencies: list[str] = field(default_factory=list)
    license: str = "MIT"
    network_policy: str = "none"
    resource_profile: ResourceProfile = field(default_factory=ResourceProfile)
    failure_modes: list[str] = field(default_factory=list)
    retry_policy: dict[str, Any] = field(default_factory=dict)
    validation_rules: list[str] = field(default_factory=list)
    evidence_output: list[str] = field(default_factory=list)
    benchmark_results: dict[str, Any] = field(default_factory=dict)
    approved_for_autonomous_use: bool = True
    deprecated_by: str | None = None

    def validate(self) -> None:
        """Ensure required fields conform to governance standard."""
        if not self.capability_id:
            raise ValueError("capability_id cannot be empty")
        if not self.version:
            raise ValueError("version cannot be empty")
        if not self.domain or not self.operation:
            raise ValueError("domain and operation must be non-empty")
        if not self.input_schema or not self.output_schema:
            raise ValueError("input_schema and output_schema are required")

    def to_dict(self) -> dict[str, Any]:
        return {
            "capability_id": self.capability_id,
            "version": self.version,
            "status": self.status.value,
            "domain": self.domain,
            "operation": self.operation,
            "input_schema": self.input_schema,
            "output_schema": self.output_schema,
            "scientific_requirements": self.scientific_requirements,
            "assumptions": self.assumptions,
            "invalid_when": self.invalid_when,
            "tool": self.tool,
            "tool_version": self.tool_version,
            "container": self.container,
            "container_digest": self.container_digest,
            "reference_dependencies": self.reference_dependencies,
            "license": self.license,
            "network_policy": self.network_policy,
            "resource_profile": self.resource_profile.to_dict(),
            "failure_modes": self.failure_modes,
            "retry_policy": self.retry_policy,
            "validation_rules": self.validation_rules,
            "evidence_output": self.evidence_output,
            "benchmark_results": self.benchmark_results,
            "approved_for_autonomous_use": self.approved_for_autonomous_use,
            "deprecated_by": self.deprecated_by,
        }


@dataclass(slots=True)
class CapabilityResult:
    """Outcome of a capability execution with provenance and artifacts."""

    capability_id: str
    version: str
    success: bool
    data: dict[str, Any] = field(default_factory=dict)
    artifacts: list[str] = field(default_factory=list)
    provenance: ExecutionProvenance | None = None
    metrics: dict[str, Any] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    execution_id: str = field(default_factory=lambda: f"cap-exec-{uuid.uuid4().hex[:8]}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "capability_id": self.capability_id,
            "version": self.version,
            "success": self.success,
            "execution_id": self.execution_id,
            "data": self.data,
            "artifacts": self.artifacts,
            "provenance": self.provenance.to_dict() if self.provenance else None,
            "metrics": self.metrics,
            "errors": self.errors,
        }
