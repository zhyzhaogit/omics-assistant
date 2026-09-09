"""Capability Registry for managing, discovering, and validating capabilities."""

from __future__ import annotations

from biomni.capability.models import Capability, CapabilityStatus


class CapabilityRegistry:
    """Registry maintaining approved and experimental scientific capabilities."""

    def __init__(self) -> None:
        self._capabilities: dict[str, dict[str, Capability]] = {}  # capability_id -> {version: Capability}

    def register(self, capability: Capability) -> None:
        """Register a new capability after validation."""
        capability.validate()
        if capability.capability_id not in self._capabilities:
            self._capabilities[capability.capability_id] = {}
        self._capabilities[capability.capability_id][capability.version] = capability

    def get(self, capability_id: str, version: str | None = None) -> Capability:
        """Retrieve capability by id and optional version. Defaults to latest registered version."""
        if capability_id not in self._capabilities:
            raise KeyError(f"Capability '{capability_id}' not found in registry")
        versions = self._capabilities[capability_id]
        if version is not None:
            if version not in versions:
                raise KeyError(f"Version '{version}' for capability '{capability_id}' not found")
            return versions[version]
        # Return latest registered
        return list(versions.values())[-1]

    def list_capabilities(
        self,
        domain: str | None = None,
        operation: str | None = None,
        status: CapabilityStatus | None = None,
    ) -> list[Capability]:
        """Filter capabilities by domain, operation, or status."""
        results: list[Capability] = []
        for versions in self._capabilities.values():
            for cap in versions.values():
                if domain is not None and cap.domain != domain:
                    continue
                if operation is not None and cap.operation != operation:
                    continue
                if status is not None and cap.status != status:
                    continue
                results.append(cap)
        return results

    def clear(self) -> None:
        """Reset registry for testing."""
        self._capabilities.clear()


_GLOBAL_REGISTRY: CapabilityRegistry | None = None


def get_capability_registry() -> CapabilityRegistry:
    """Retrieve or initialize the global CapabilityRegistry."""
    global _GLOBAL_REGISTRY
    if _GLOBAL_REGISTRY is None:
        _GLOBAL_REGISTRY = CapabilityRegistry()
        from biomni.capability.bulk_rna import register_bulk_rna_capabilities
        register_bulk_rna_capabilities(_GLOBAL_REGISTRY)
    return _GLOBAL_REGISTRY
