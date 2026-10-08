"""Unit tests for governance storage persistence in FusionStorage."""

import tempfile
import pytest
from biomni.governance import ResearchContract, DatasetManifest, ValidationResult, Claim
from services.fusion_api.app.storage import MemoryFusionStorage, SQLiteFusionStorage
from services.fusion_api.app.main_models import ChatSession


@pytest.fixture(params=["memory", "sqlite"])
def storage(request, tmp_path):
    if request.param == "memory":
        return MemoryFusionStorage()
    else:
        db_path = str(tmp_path / "test.sqlite3")
        s = SQLiteFusionStorage(db_path)
        s.create_session(ChatSession(id="sess-gov-test"))
        return s


def test_research_contract_persistence(storage):
    contract = ResearchContract(
        session_id="sess-gov-test",
        primary_question="Differential expression between tumor and normal",
        modality="bulk_rna_seq",
        comparison="tumor_vs_normal",
        covariates=["age", "sex"],
        minimum_replicates_per_group=2,
    )
    storage.save_research_contract("sess-gov-test", contract.to_dict())
    retrieved = storage.get_research_contract("sess-gov-test")
    assert retrieved is not None
    assert retrieved["primary_question"] == "Differential expression between tumor and normal"
    assert retrieved["covariates"] == ["age", "sex"]
    assert retrieved["minimum_replicates_per_group"] == 2


def test_dataset_manifest_persistence(storage):
    manifest = DatasetManifest(
        dataset_id="ds-001",
        session_id="sess-gov-test",
        sample_count=6,
        feature_count=50,
        groups={"control": 3, "treated": 3},
        validation_status="PASSED",
    )
    storage.save_dataset_manifest("sess-gov-test", manifest.to_dict())
    retrieved = storage.get_dataset_manifest("sess-gov-test")
    assert retrieved is not None
    assert retrieved["sample_count"] == 6
    assert retrieved["groups"] == {"control": 3, "treated": 3}
    assert retrieved["validation_status"] == "PASSED"


def test_validation_results_persistence(storage):
    results = [
        ValidationResult(
            gate_type="computational",
            check_name="sample_metadata_match",
            passed=True,
            severity="INFO",
            message="All samples match.",
        ).to_dict(),
        ValidationResult(
            gate_type="statistical",
            check_name="biological_replication",
            passed=True,
            severity="INFO",
            message="n=3 >= 2 satisfies replication requirements.",
        ).to_dict(),
    ]
    storage.save_validation_results("sess-gov-test", results)
    retrieved = storage.get_validation_results("sess-gov-test")
    assert len(retrieved) == 2
    assert retrieved[0]["check_name"] == "sample_metadata_match"
    assert retrieved[0]["passed"] is True
    assert retrieved[1]["check_name"] == "biological_replication"


def test_claims_persistence(storage):
    claim = Claim(
        claim_id="C001",
        session_id="sess-gov-test",
        statement="13 significant DEGs detected between treated and control.",
        claim_type="differential_expression",
        provenance={
            "execution_id": "exec-001",
            "runner_backend": "docker",
            "image_digest": "sha256:574316e2...",
            "output_artifacts": [{"filename": "de_results.csv", "sha256": "sha256:abcdef..."}],
        },
        effect_summary={"degs": 13, "up": 8, "down": 5},
    )
    storage.save_claim("sess-gov-test", claim.to_dict())
    claims = storage.get_claims("sess-gov-test")
    assert len(claims) == 1
    assert claims[0]["claim_id"] == "C001"
    assert claims[0]["allowed_inference"] == "association"
    assert claims[0]["provenance"]["runner_backend"] == "docker"
    assert claims[0]["provenance"]["output_artifacts"][0]["filename"] == "de_results.csv"


def test_evidences_persistence(storage):
    from biomni.governance import MethodologicalEvidence, BiologicalEvidence
    meth_ev = MethodologicalEvidence(
        id="METH-TEST-1",
        hierarchy="PEER_REVIEWED_METHOD",
        title="DESeq2 methodology paper",
        pmid="25516281",
        source="Genome Biology",
        statistical_hypothesis="Dispersion shrinkage model",
        methodology_statement="Shrinkage of dispersions and fold changes.",
    )
    bio_ev = BiologicalEvidence(
        id="BIO-TEST-1",
        hierarchy="IN_VITRO_ASSAY",
        gene_or_feature="CXCL8",
        biological_context="Monocytes",
        title="CXCL8 regulation",
        source="Cytokine",
        findings_summary="Induced by inflammation",
        validation_statement="Replication of immune response",
    )
    storage.save_evidences("sess-gov-test", [meth_ev.to_dict(), bio_ev.to_dict()])
    evidences = storage.get_evidences("sess-gov-test")
    assert len(evidences) == 2
    assert evidences[0]["id"] == "METH-TEST-1"
    assert evidences[0]["hierarchy"] == "PEER_REVIEWED_METHOD"
    assert evidences[1]["id"] == "BIO-TEST-1"
    assert evidences[1]["hierarchy"] == "IN_VITRO_ASSAY"
    assert evidences[1]["gene_or_feature"] == "CXCL8"


def test_research_brief_persistence(storage):
    from biomni.evidence.models import ResearchBrief, Citation
    brief = ResearchBrief(
        session_id="sess-gov-test",
        title="Test Brief",
        research_question="Does perturbation alter expression?",
        key_citations=[Citation(source="PubMed", citation_id="PMID:1234", title="Test Paper")],
        risk_assessment="LOW",
    )
    storage.save_research_brief("sess-gov-test", brief.to_dict())
    retrieved = storage.get_research_brief("sess-gov-test")
    assert retrieved is not None
    assert retrieved["title"] == "Test Brief"
    assert retrieved["risk_assessment"] == "LOW"
    assert len(retrieved["key_citations"]) == 1
    assert retrieved["key_citations"][0]["citation_id"] == "PMID:1234"


def test_critic_review_persistence(storage):
    from biomni.critic.models import CriticReview, CriticFinding, CriticVerdict
    review = CriticReview(
        session_id="sess-gov-test",
        verdict=CriticVerdict.REVISE_REQUIRED,
        summary="Revision required due to causal verbs",
        findings=[
            CriticFinding(
                severity="HIGH",
                category="CAUSAL_OVERCLAIM",
                target_gene_or_claim="Claim-1",
                description="Overclaimed causality",
                recommendation="Use association language",
            )
        ],
        risk_score=0.65,
    )
    storage.save_critic_review("sess-gov-test", review.to_dict())
    retrieved = storage.get_critic_review("sess-gov-test")
    assert retrieved is not None
    assert retrieved["verdict"] == "REVISE_REQUIRED"
    assert retrieved["risk_score"] == 0.65
    assert len(retrieved["findings"]) == 1
    assert retrieved["findings"][0]["category"] == "CAUSAL_OVERCLAIM"


def test_signoff_persistence(storage):
    from biomni.report.models import ScientistSignoff
    signoff = ScientistSignoff(
        session_id="sess-gov-test",
        signer_name="Dr. Jane Smith",
        signer_role="Principal Investigator",
        decision="APPROVED_FOR_PUBLICATION",
        review_notes="Verified and signed.",
        signature_hash="sha256:abc123def456",
    )
    storage.save_signoff("sess-gov-test", signoff.to_dict())
    retrieved = storage.get_signoff("sess-gov-test")
    assert retrieved is not None
    assert retrieved["signer_name"] == "Dr. Jane Smith"
    assert retrieved["decision"] == "APPROVED_FOR_PUBLICATION"
    assert retrieved["signature_hash"] == "sha256:abc123def456"
