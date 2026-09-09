"""Unit tests for Capability models and CapabilityRegistry."""

from __future__ import annotations

import pytest

from biomni.capability.models import (
    Capability,
    CapabilityResult,
    CapabilityStatus,
    ResourceProfile,
)
from biomni.capability.registry import CapabilityRegistry, get_capability_registry


def test_capability_model_validation():
    """Verify Capability model validation enforces required fields."""
    with pytest.raises(ValueError, match="capability_id cannot be empty"):
        cap = Capability(
            capability_id="",
            version="0.1.0",
            status=CapabilityStatus.VALIDATED,
            domain="bulk_rna",
            operation="differential_expression",
            input_schema={"type": "object"},
            output_schema={"type": "object"},
        )
        cap.validate()

    with pytest.raises(ValueError, match="input_schema and output_schema are required"):
        cap = Capability(
            capability_id="test.cap",
            version="0.1.0",
            status=CapabilityStatus.VALIDATED,
            domain="bulk_rna",
            operation="differential_expression",
            input_schema={},
            output_schema={},
        )
        cap.validate()


def test_capability_registry_crud_and_lookup():
    """Verify registry registers, stores versions, and queries capabilities."""
    reg = CapabilityRegistry()
    cap1 = Capability(
        capability_id="test.engine_a",
        version="0.1.0",
        status=CapabilityStatus.EXPERIMENTAL,
        domain="bulk_rna",
        operation="deg",
        input_schema={"type": "object"},
        output_schema={"type": "object"},
    )
    cap2 = Capability(
        capability_id="test.engine_a",
        version="0.2.0",
        status=CapabilityStatus.VALIDATED,
        domain="bulk_rna",
        operation="deg",
        input_schema={"type": "object"},
        output_schema={"type": "object"},
    )
    cap3 = Capability(
        capability_id="test.qc",
        version="0.1.0",
        status=CapabilityStatus.VALIDATED,
        domain="single_cell",
        operation="qc",
        input_schema={"type": "object"},
        output_schema={"type": "object"},
    )

    reg.register(cap1)
    reg.register(cap2)
    reg.register(cap3)

    # Latest version lookup
    assert reg.get("test.engine_a").version == "0.2.0"
    # Specific version lookup
    assert reg.get("test.engine_a", "0.1.0").status == CapabilityStatus.EXPERIMENTAL

    # Query by domain
    bulk_caps = reg.list_capabilities(domain="bulk_rna")
    assert len(bulk_caps) == 2

    # Query by status
    val_caps = reg.list_capabilities(status=CapabilityStatus.VALIDATED)
    assert len(val_caps) == 2


def test_global_registry_initialization_with_builtin_capabilities():
    """Verify global registry initializes with bulk RNA capabilities."""
    reg = get_capability_registry()
    deseq2 = reg.get("bulk_rna.deseq2")
    edger = reg.get("bulk_rna.edger")
    consensus = reg.get("bulk_rna.dual_consensus")

    assert deseq2.domain == "bulk_rna"
    assert edger.domain == "bulk_rna"
    assert consensus.operation == "consensus_arbitration"
    assert consensus.approved_for_autonomous_use is True
