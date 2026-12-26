"""Governed Scientific Memory Service.

Enforces scope restriction, context matching, biological boundaries,
and anti-generalization rules as required by BioMesh v2.0 Section 8.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from omics_assistant.memory.models import (
    MemoryConfidence,
    MemoryRecallQuery,
    MemoryScope,
    MemoryType,
    ScientificMemory,
)

logger = logging.getLogger(__name__)


class GovernedMemoryService:
    """Service governing scientific memory lifecycle and anti-generalization guardrails."""

    def __init__(self, storage: Any = None) -> None:
        self.storage = storage

    def record_memory(
        self,
        statement: str,
        memory_type: MemoryType = MemoryType.SEMANTIC,
        source: str = "",
        project_id: str | None = None,
        session_id: str | None = None,
        scope: MemoryScope = MemoryScope.PROJECT,
        organism: str | None = None,
        assay: str | None = None,
        condition: str | None = None,
        generalizable: bool = False,
        confidence: MemoryConfidence = MemoryConfidence.MEDIUM,
        approved_by: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> ScientificMemory:
        """Create and persist a new Governed Scientific Memory.

        ANTI-GENERALIZATION GUARDRAIL:
        A memory cannot be declared global/generalizable without human scientist approval.
        """
        # Enforce anti-generalization guardrail
        if (generalizable or scope == MemoryScope.GLOBAL) and approved_by is None:
            logger.warning(
                "Memory anti-generalization guardrail: cannot create global/generalizable memory without human approval. "
                "Demoting to project scope and ungeneralizable."
            )
            generalizable = False
            scope = MemoryScope.PROJECT if project_id else MemoryScope.SESSION

        memory = ScientificMemory(
            memory_type=memory_type,
            statement=statement,
            source=source,
            project_id=project_id,
            session_id=session_id,
            scope=scope,
            organism=organism,
            assay=assay,
            condition=condition,
            generalizable=generalizable,
            confidence=confidence,
            approved_by=approved_by,
            validated_at=datetime.now(UTC).isoformat() if approved_by else None,
            metadata=metadata or {},
        )

        if self.storage is not None and hasattr(self.storage, "save_scientific_memory"):
            self.storage.save_scientific_memory(memory.to_dict())

        return memory

    def recall_memories(
        self,
        query: MemoryRecallQuery,
    ) -> list[ScientificMemory]:
        """Retrieve admissible scientific memories matching biological and project boundaries.

        Guarantees:
        1. Never returns expired or superseded memories.
        2. Never leaks session-private or project-private memories outside their scope.
        3. Never applies cross-species parameters (e.g. mouse to human) unless explicitly generalizable.
        4. Never applies cross-modality parameters (e.g. bulk RNA-seq to scRNA-seq) unless generalizable.
        """
        candidates: list[ScientificMemory] = []

        if self.storage is not None and hasattr(self.storage, "list_scientific_memories"):
            raw_memories = self.storage.list_scientific_memories(
                project_id=query.project_id,
                include_global=query.include_global,
            )
            candidates = [ScientificMemory.from_dict(m) for m in raw_memories]

        # Apply context and boundary filters
        admissible: list[ScientificMemory] = []
        for mem in candidates:
            if not mem.matches_context(
                target_organism=query.target_organism,
                target_assay=query.target_assay,
                target_condition=query.target_condition,
                project_id=query.project_id,
                session_id=query.session_id,
            ):
                continue

            if query.memory_types and mem.memory_type not in query.memory_types:
                continue

            if query.approved_only and not mem.approved_by:
                continue

            if query.min_confidence:
                conf_order = {MemoryConfidence.LOW: 0, MemoryConfidence.MEDIUM: 1, MemoryConfidence.HIGH: 2}
                if conf_order.get(mem.confidence, 0) < conf_order.get(query.min_confidence, 0):
                    continue

            admissible.append(mem)

        # Sort: Approved first, then HIGH confidence, then newest
        def sort_key(m: ScientificMemory):
            conf_val = (
                2 if m.confidence == MemoryConfidence.HIGH else (1 if m.confidence == MemoryConfidence.MEDIUM else 0)
            )
            app_val = 1 if m.approved_by is not None else 0
            return (app_val, conf_val, m.created_at)

        admissible.sort(key=sort_key, reverse=True)
        return admissible[: query.limit]

    def distill_from_session(
        self,
        session_id: str,
        contract: dict[str, Any],
        claim: dict[str, Any],
        signoff: dict[str, Any] | None = None,
        project_id: str | None = None,
    ) -> ScientificMemory:
        """Distill a verified Claim and Peer Scientist Signoff into persistent Governed Memory."""
        stmt = claim.get("statement", "")
        cid = claim.get("claim_id", f"claim-{session_id[:8]}")
        organism = contract.get("organism") or "unspecified"
        assay = contract.get("modality") or "unspecified"
        condition = contract.get("comparison") or "unspecified"

        decision = str(signoff.get("decision", "")).upper() if signoff else ""
        is_signed = decision in {"APPROVED", "APPROVED_FOR_PUBLICATION"}
        confidence = MemoryConfidence.HIGH if is_signed else MemoryConfidence.MEDIUM
        signer = signoff.get("signer_name") if signoff and is_signed else None

        return self.record_memory(
            statement=stmt,
            memory_type=MemoryType.SEMANTIC,
            source=f"session:{session_id}#claim:{cid}",
            project_id=project_id,
            session_id=session_id,
            scope=MemoryScope.PROJECT,
            organism=organism,
            assay=assay,
            condition=condition,
            generalizable=False,  # Specific biological response, strictly bounded
            confidence=confidence,
            approved_by=signer,
            metadata={
                "claim_id": cid,
                "effect_summary": claim.get("effect_summary", {}),
                "signoff_hash": signoff.get("signature_hash") if signoff else None,
            },
        )

    def approve_memory(
        self,
        memory_id: str,
        approver_name: str,
        *,
        generalizable: bool = False,
        scope: MemoryScope | None = None,
    ) -> ScientificMemory | None:
        """Approve and optionally promote a memory."""
        if self.storage is None or not hasattr(self.storage, "get_scientific_memory"):
            return None

        mem_dict = self.storage.get_scientific_memory(memory_id)
        if not mem_dict:
            return None

        mem = ScientificMemory.from_dict(mem_dict)
        mem.approved_by = approver_name
        mem.validated_at = datetime.now(UTC).isoformat()
        mem.confidence = MemoryConfidence.HIGH
        if generalizable:
            mem.generalizable = True
        if scope is not None:
            mem.scope = scope

        self.storage.save_scientific_memory(mem.to_dict())
        return mem

    def supersede_memory(
        self,
        old_memory_id: str,
        new_memory_id: str,
    ) -> bool:
        """Mark an older memory as superseded by a newer validated finding."""
        if self.storage is None or not hasattr(self.storage, "get_scientific_memory"):
            return False

        old_dict = self.storage.get_scientific_memory(old_memory_id)
        if not old_dict:
            return False

        old_mem = ScientificMemory.from_dict(old_dict)
        old_mem.superseded_by = new_memory_id
        self.storage.save_scientific_memory(old_mem.to_dict())
        return True
