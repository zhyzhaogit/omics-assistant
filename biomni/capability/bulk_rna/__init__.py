"""Bulk RNA-seq capabilities for BioMesh v2.0."""

from __future__ import annotations

from biomni.capability.bulk_rna.deseq2_capability import (
    DESEQ2_CAPABILITY_SPEC,
    PyDESeq2Capability,
)
from biomni.capability.bulk_rna.dual_consensus import (
    DUAL_CONSENSUS_CAPABILITY_SPEC,
    DualEngineConsensusArbitration,
)
from biomni.capability.bulk_rna.edger_capability import (
    EDGER_CAPABILITY_SPEC,
    EdgeRCapability,
)


def register_bulk_rna_capabilities(registry) -> None:
    """Register all built-in bulk RNA capabilities into the registry."""
    registry.register(DESEQ2_CAPABILITY_SPEC)
    registry.register(EDGER_CAPABILITY_SPEC)
    registry.register(DUAL_CONSENSUS_CAPABILITY_SPEC)


__all__ = [
    "DESEQ2_CAPABILITY_SPEC",
    "EDGER_CAPABILITY_SPEC",
    "DUAL_CONSENSUS_CAPABILITY_SPEC",
    "PyDESeq2Capability",
    "EdgeRCapability",
    "DualEngineConsensusArbitration",
    "register_bulk_rna_capabilities",
]
