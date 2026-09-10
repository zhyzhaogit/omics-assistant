"""Data models for Governed Scientific Memory (BioMesh v2.0 Section 8).

Defines typed memory schemas for working, episodic, semantic, and procedural memories,
with explicit anti-generalization scopes, species/assay boundaries, and scientist approval.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class MemoryType(str, Enum):
    """Categorization of scientific memory according to cognitive longevity and function."""

    WORKING = "working"        # Current active state, volatile execution context
    EPISODIC = "episodic"      # Past session outcomes, scientist review feedback, fault traces
    SEMANTIC = "semantic"      # Verified biological claims, validated biomarker priors, literature facts
    PROCEDURAL = "procedural"  # Validated tool configurations, QC thresholds, SOP rules


class MemoryScope(str, Enum):
    """Access envelope restricting memory recall to prevent out-of-domain leakage."""

    SESSION = "session"  # Applicable strictly to the originating session
    PROJECT = "project"  # Applicable to any session within the same research project
    GLOBAL = "global"    # General scientific methodology (requires explicit human scientist approval)


class MemoryConfidence(str, Enum):
    """Confidence calibration for memory statements."""

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


@dataclass(slots=True)
class ScientificMemory:
    """A governed unit of scientific memory with strict context boundaries.
    
    Prevents erroneous parameter over-generalization (e.g. applying a specific cell-line
    filter or disease-specific parameter to unrelated experimental assays).
    """

    memory_id: str = field(default_factory=lambda: f"mem-{uuid.uuid4().hex[:10]}")
    memory_type: MemoryType = MemoryType.SEMANTIC
    statement: str = ""
    source: str = ""  # e.g., 'session:sess-b65f39', 'claim:CLAIM-B65F395F', 'doi:10.1371/journal.pone.0099625'
    project_id: str | None = None
    session_id: str | None = None
    scope: MemoryScope = MemoryScope.PROJECT

    # Strict biological and experimental boundary tags
    organism: str | None = None   # e.g., 'human', 'mouse'
    assay: str | None = None      # e.g., 'bulk_rna_seq', 'scrna_seq'
    condition: str | None = None  # e.g., 'dexamethasone_treatment', 'airway_smooth_muscle'

    # Governance & Anti-Generalization Guardrails
    generalizable: bool = False  # NEVER auto-generalize specific findings across assays/species
    confidence: MemoryConfidence = MemoryConfidence.MEDIUM
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    validated_at: str | None = None
    valid_until: str | None = None
    approved_by: str | None = None  # Human scientist reviewer ID / name
    superseded_by: str | None = None  # ID of replacing memory when updated/deprecated

    metadata: dict[str, Any] = field(default_factory=dict)

    def is_valid(self) -> bool:
        """Check if memory is active and has not expired or been superseded."""
        if self.superseded_by is not None:
            return False
        if self.valid_until is not None:
            try:
                exp = datetime.fromisoformat(self.valid_until)
                if exp < datetime.now(timezone.utc):
                    return False
            except Exception:
                pass
        return True

    def matches_context(
        self,
        *,
        target_organism: str | None = None,
        target_assay: str | None = None,
        target_condition: str | None = None,
        project_id: str | None = None,
        session_id: str | None = None,
    ) -> bool:
        """Evaluate whether this memory is strictly admissible for a target scientific context."""
        if not self.is_valid():
            return False

        # Scope accessibility check
        if self.scope == MemoryScope.SESSION:
            if session_id is None or self.session_id != session_id:
                return False
        elif self.scope == MemoryScope.PROJECT:
            if project_id is None or self.project_id != project_id:
                # If not in the same project, reject unless explicitly generalizable AND approved
                if not (self.generalizable and self.approved_by is not None):
                    return False
        elif self.scope == MemoryScope.GLOBAL:
            # Global memory requires explicit approval
            if not (self.generalizable or self.approved_by is not None):
                return False

        # Organism boundary check (strict: cannot cross species without generalizable flag)
        if self.organism is not None and target_organism is not None:
            if self.organism.lower() != target_organism.lower():
                return False

        # Assay boundary check (strict: cannot cross modalities e.g. bulk RNA -> scRNA)
        if self.assay is not None and target_assay is not None:
            if self.assay.lower() != target_assay.lower():
                return False

        # Condition matching: if condition is specified, ensure it doesn't conflict
        if self.condition is not None and target_condition is not None:
            if (
                self.condition.lower() not in target_condition.lower()
                and target_condition.lower() not in self.condition.lower()
            ):
                # If it's condition-specific and not generalizable, reject
                if not self.generalizable:
                    return False

        return True

    def to_dict(self) -> dict[str, Any]:
        return {
            "memory_id": self.memory_id,
            "memory_type": self.memory_type.value if isinstance(self.memory_type, MemoryType) else str(self.memory_type),
            "statement": self.statement,
            "source": self.source,
            "project_id": self.project_id,
            "session_id": self.session_id,
            "scope": self.scope.value if isinstance(self.scope, MemoryScope) else str(self.scope),
            "organism": self.organism,
            "assay": self.assay,
            "condition": self.condition,
            "generalizable": self.generalizable,
            "confidence": self.confidence.value if isinstance(self.confidence, MemoryConfidence) else str(self.confidence),
            "created_at": self.created_at,
            "validated_at": self.validated_at,
            "valid_until": self.valid_until,
            "approved_by": self.approved_by,
            "superseded_by": self.superseded_by,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ScientificMemory:
        m_type = data.get("memory_type", MemoryType.SEMANTIC.value)
        try:
            m_type_enum = MemoryType(m_type)
        except ValueError:
            m_type_enum = MemoryType.SEMANTIC

        scope_val = data.get("scope", MemoryScope.PROJECT.value)
        try:
            scope_enum = MemoryScope(scope_val)
        except ValueError:
            scope_enum = MemoryScope.PROJECT

        conf_val = data.get("confidence", MemoryConfidence.MEDIUM.value)
        try:
            conf_enum = MemoryConfidence(conf_val)
        except ValueError:
            conf_enum = MemoryConfidence.MEDIUM

        return cls(
            memory_id=data.get("memory_id", f"mem-{uuid.uuid4().hex[:10]}"),
            memory_type=m_type_enum,
            statement=data.get("statement", ""),
            source=data.get("source", ""),
            project_id=data.get("project_id"),
            session_id=data.get("session_id"),
            scope=scope_enum,
            organism=data.get("organism"),
            assay=data.get("assay"),
            condition=data.get("condition"),
            generalizable=bool(data.get("generalizable", False)),
            confidence=conf_enum,
            created_at=data.get("created_at", datetime.now(timezone.utc).isoformat()),
            validated_at=data.get("validated_at"),
            valid_until=data.get("valid_until"),
            approved_by=data.get("approved_by"),
            superseded_by=data.get("superseded_by"),
            metadata=data.get("metadata", {}),
        )


@dataclass(slots=True)
class MemoryRecallQuery:
    """Query object for governed memory retrieval with biological and methodological filters."""

    project_id: str | None = None
    session_id: str | None = None
    target_organism: str | None = None
    target_assay: str | None = None
    target_condition: str | None = None
    memory_types: list[MemoryType] | None = None
    min_confidence: MemoryConfidence | None = None
    approved_only: bool = False
    include_global: bool = True
    limit: int = 10
