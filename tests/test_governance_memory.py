"""Unit tests for BioMesh v2.0 Governed Scientific Memory (Section 8)."""

from datetime import UTC, datetime, timedelta

from omics_assistant.critic.agent import CriticAgent
from omics_assistant.memory.models import (
    MemoryConfidence,
    MemoryRecallQuery,
    MemoryScope,
    MemoryType,
    ScientificMemory,
)
from omics_assistant.memory.service import GovernedMemoryService
from services.fusion_api.app.storage import SQLiteFusionStorage


def test_memory_models_and_serialization():
    mem = ScientificMemory(
        statement="CRISPLD2 is significantly induced by dexamethasone in human HASM cells.",
        memory_type=MemoryType.SEMANTIC,
        source="claim:CLAIM-TEST",
        project_id="proj-1",
        session_id="sess-1",
        organism="human",
        assay="bulk_rna_seq",
        condition="dexamethasone_treatment",
        confidence=MemoryConfidence.HIGH,
        approved_by="Dr. Elena Rostova",
    )
    d = mem.to_dict()
    assert d["organism"] == "human"
    assert d["confidence"] == "high"
    assert d["approved_by"] == "Dr. Elena Rostova"

    recovered = ScientificMemory.from_dict(d)
    assert recovered.statement == mem.statement
    assert recovered.is_valid() is True


def test_memory_superseded_and_expired():
    # Superseded memory
    mem_old = ScientificMemory(
        statement="Preliminary hypothesis",
        superseded_by="mem-new-123",
    )
    assert mem_old.is_valid() is False

    # Expired memory
    yesterday = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    mem_exp = ScientificMemory(
        statement="Temporary pilot note",
        valid_until=yesterday,
    )
    assert mem_exp.is_valid() is False


def test_anti_generalization_guardrail():
    service = GovernedMemoryService()

    # Attempt to create unapproved global/generalizable memory -> MUST demote
    mem_unapproved = service.record_memory(
        statement="All single-cell filtering should use mt <= 20%",
        memory_type=MemoryType.PROCEDURAL,
        project_id="proj-1",
        scope=MemoryScope.GLOBAL,
        generalizable=True,
        approved_by=None,  # No scientist sign-off!
    )
    assert mem_unapproved.generalizable is False
    assert mem_unapproved.scope == MemoryScope.PROJECT

    # Approved memory can be generalizable
    mem_approved = service.record_memory(
        statement="Empirical Bayes dispersion shrinkage is standard for negative binomial bulk RNA-seq.",
        memory_type=MemoryType.PROCEDURAL,
        scope=MemoryScope.GLOBAL,
        generalizable=True,
        approved_by="Dr. Elena Rostova",
    )
    assert mem_approved.generalizable is True
    assert mem_approved.scope == MemoryScope.GLOBAL


def test_biological_boundary_enforcement():
    service = GovernedMemoryService()
    mem = service.record_memory(
        statement="CRISPLD2 is induced in human airway cells by glucocorticoids.",
        project_id="proj-1",
        organism="human",
        assay="bulk_rna_seq",
        condition="dexamethasone",
        generalizable=False,
    )

    # 1. Matching context -> Admissible
    assert (
        mem.matches_context(
            target_organism="human",
            target_assay="bulk_rna_seq",
            target_condition="dexamethasone",
            project_id="proj-1",
        )
        is True
    )

    # 2. Species mismatch (human memory -> mouse study) -> Rejected!
    assert (
        mem.matches_context(
            target_organism="mouse",
            target_assay="bulk_rna_seq",
            target_condition="dexamethasone",
            project_id="proj-1",
        )
        is False
    )

    # 3. Assay mismatch (bulk RNA-seq -> scRNA-seq) -> Rejected!
    assert (
        mem.matches_context(
            target_organism="human",
            target_assay="scrna_seq",
            target_condition="dexamethasone",
            project_id="proj-1",
        )
        is False
    )

    # 4. Condition conflict (dexamethasone -> lipopolysaccharide) -> Rejected!
    assert (
        mem.matches_context(
            target_organism="human",
            target_assay="bulk_rna_seq",
            target_condition="lipopolysaccharide",
            project_id="proj-1",
        )
        is False
    )


def test_cross_session_recall_with_storage():
    storage = SQLiteFusionStorage(":memory:")
    service = GovernedMemoryService(storage)

    # Distill from Session A in Proj-1
    contract_a = {"organism": "human", "modality": "bulk_rna_seq", "comparison": "treated_vs_control"}
    claim_a = {
        "claim_id": "CLAIM-01",
        "statement": "Dual-engine consensus identified CRISPLD2 upregulated in human airway cells.",
        "effect_summary": {"total_degs": 689, "up": 371},
    }
    signoff_a = {"signer_name": "Dr. Elena Rostova", "decision": "approved", "signature_hash": "abc123hash"}

    service.distill_from_session(
        session_id="sess-A",
        contract=contract_a,
        claim=claim_a,
        signoff=signoff_a,
        project_id="proj-1",
    )

    # Session B in SAME project & matching context -> Should recall Session A's finding
    recalled_b = service.recall_memories(
        MemoryRecallQuery(
            project_id="proj-1",
            session_id="sess-B",
            target_organism="human",
            target_assay="bulk_rna_seq",
            target_condition="treated_vs_control",
        )
    )
    assert len(recalled_b) == 1
    assert "CRISPLD2" in recalled_b[0].statement
    assert recalled_b[0].approved_by == "Dr. Elena Rostova"

    # Session C in DIFFERENT project & organism -> Must NOT leak
    recalled_c = service.recall_memories(
        MemoryRecallQuery(
            project_id="proj-2",
            session_id="sess-C",
            target_organism="mouse",
            target_assay="bulk_rna_seq",
            target_condition="treated_vs_control",
        )
    )
    assert len(recalled_c) == 0


def test_distilled_memory_does_not_invent_scope_or_approval():
    service = GovernedMemoryService()

    memory = service.distill_from_session(
        session_id="sess-generic",
        contract={},
        claim={"claim_id": "claim-1", "statement": "Exploratory pattern observed."},
        signoff={"signer_name": "Reviewer", "decision": "REVISE_REQUIRED"},
        project_id="proj-1",
    )

    assert memory.organism == "unspecified"
    assert memory.assay == "unspecified"
    assert memory.condition == "unspecified"
    assert memory.approved_by is None
    assert memory.confidence == MemoryConfidence.MEDIUM


def test_critic_memory_contradiction_detection():
    critic = CriticAgent()
    approved_memory = ScientificMemory(
        memory_id="mem-gse52778",
        statement="CRISPLD2 is strongly upregulated (mean log2FC = +2.62) in response to dexamethasone.",
        organism="human",
        assay="bulk_rna_seq",
        condition="dexamethasone",
        approved_by="Dr. Elena Rostova",
        confidence=MemoryConfidence.HIGH,
    )

    # A rogue or flawed claim asserting CRISPLD2 is downregulated
    contradicting_claim = {
        "claim_id": "CLAIM-ROGUE",
        "statement": "Treatment caused significant downregulation of CRISPLD2 in airway smooth muscle.",
    }

    review = critic.review(
        session_id="sess-test",
        contract={"study_type": "observational"},
        claims=[contradicting_claim],
        memories=[approved_memory],
    )

    # Must flag contradiction finding
    contradiction_findings = [f for f in review.findings if f.category == "MEMORY_CONTRADICTION"]
    assert len(contradiction_findings) == 1
    assert "CRISPLD2" in contradiction_findings[0].target_gene_or_claim
    assert review.verdict in ("REVISE_REQUIRED", "APPROVED_WITH_WARNINGS")
