"""Unit tests for decoupled ResultProvenance, MethodologicalEvidence, BiologicalEvidence, and Claim binding."""

import pytest

from omics_assistant.governance import (
    CURATED_BIOLOGICAL_EVIDENCES,
    CURATED_METHODOLOGICAL_EVIDENCES,
    ArtifactRecord,
    BiologicalEvidence,
    Claim,
    LiteratureEvidenceService,
    MethodologicalEvidence,
    ResultProvenance,
)


def test_methodological_evidence_instantiation():
    ev = MethodologicalEvidence(
        id="METH-TEST-001",
        hierarchy="PEER_REVIEWED_METHOD",
        title="Moderated estimation of fold change and dispersion",
        authors=["Love M", "Huber W"],
        source="Genome Biology",
        year=2014,
        doi="10.1186/s13059-014-0550-8",
        pmid="25516281",
        statistical_hypothesis="Empirical Bayes shrinkage models dispersion reliably.",
        methodology_statement="Shrinks dispersion towards trend curve.",
    )
    assert ev.id == "METH-TEST-001"
    assert ev.hierarchy == "PEER_REVIEWED_METHOD"
    assert ev.citation_str == "Love et al. (2014) _Genome Biology_"
    d = ev.to_dict()
    assert d["pmid"] == "25516281"
    assert d["hierarchy"] == "PEER_REVIEWED_METHOD"


def test_biological_evidence_instantiation():
    bio = BiologicalEvidence(
        id="BIO-TEST-001",
        hierarchy="IN_VITRO_ASSAY",
        gene_or_feature="CXCL8",
        biological_context="Human monocytes under LPS stimulation",
        title="Transcriptional induction of CXCL8/IL-8",
        authors=["Matsushima K", "Yang D"],
        source="Cytokine Review",
        year=2022,
        findings_summary="CXCL8 is rapidly induced by NF-kB activation.",
        validation_statement="Observed log2FC=3.2 matches expected immune activation.",
    )
    assert bio.id == "BIO-TEST-001"
    assert bio.hierarchy == "IN_VITRO_ASSAY"
    assert bio.gene_or_feature == "CXCL8"
    assert bio.citation_str == "Matsushima et al. (2022) _Cytokine Review_"


def test_claim_decoupled_binding():
    meth_ev = CURATED_METHODOLOGICAL_EVIDENCES["deseq2"]
    bio_ev = CURATED_BIOLOGICAL_EVIDENCES["cxcl8_inflammation"]

    prov = ResultProvenance(
        execution_id="exec-12345",
        runner_backend="docker",
        image="local/biomni-executor:latest",
        image_digest="sha256:574316e275b8...",
        code_hash="sha256:abcd1234...",
        input_hashes={"counts.csv": "sha256:998877..."},
        output_artifacts=[
            ArtifactRecord(
                artifact_id="art-001",
                session_id="sess-123",
                path="/workspace/deg.csv",
                filename="deg.csv",
                sha256="sha256:11223344...",
                size_bytes=1024,
            )
        ],
        parameters={"design": "~ condition", "min_count": 10},
        duration_seconds=2.45,
        exit_code=0,
    )

    claim = Claim(
        claim_id="CLAIM-TEST-1",
        session_id="sess-123",
        statement="Identified 12 significant DEGs including pro-inflammatory marker CXCL8.",
        claim_type="differential_expression",
        status="supported",
        confidence="high",
        provenance=prov,
        methodological_evidence=[meth_ev],
        biological_evidence=[bio_ev],
        effect_summary={"total_degs": 12, "top_gene": "CXCL8"},
    )

    assert claim.provenance is not None
    assert claim.provenance.runner_backend == "docker"
    assert len(claim.provenance.output_artifacts) == 1
    assert len(claim.methodological_evidence) == 1
    assert claim.methodological_evidence[0].hierarchy == "PEER_REVIEWED_METHOD"
    assert len(claim.biological_evidence) == 1
    assert claim.biological_evidence[0].hierarchy == "IN_VITRO_ASSAY"

    d = claim.to_dict()
    assert d["provenance"]["runner_backend"] == "docker"
    assert d["methodological_evidence"][0]["id"] == "METH-PMID-25516281"
    assert d["biological_evidence"][0]["gene_or_feature"] == "CXCL8"


def test_match_methodological_evidence():
    svc = LiteratureEvidenceService()
    evidences = svc.match_methodological_evidence(
        modality="bulk_rna_seq",
        text_context="Run PyDESeq2 negative binomial model to detect DEGs",
    )
    ids = [e.id for e in evidences]
    assert "METH-PMID-37698848" in ids  # PyDESeq2
    assert "METH-PMID-25516281" in ids  # DESeq2
    assert "METH-DOI-10.1111-j.2517-6161.1995.tb02031.x" in ids  # BH FDR
    assert "METH-PMID-25150838" in ids  # SEQC guideline


def test_match_biological_evidence():
    svc = LiteratureEvidenceService()
    evidences = svc.match_biological_evidence(
        candidate_genes=["CXCL8", "IL6"],
        text_context="monocyte inflammatory response",
    )
    gene_symbols = [e.gene_or_feature for e in evidences]
    assert "CXCL8" in gene_symbols
    assert "IL6" in gene_symbols


def test_unmatched_context_does_not_invent_biological_or_methodological_evidence():
    svc = LiteratureEvidenceService()

    assert svc.match_biological_evidence(text_context="treated samples from an unspecified assay") == []
    assert svc.match_methodological_evidence(modality="unspecified", text_context="explore the uploaded matrix") == []


@pytest.mark.live
def test_search_europe_pmc_integration():
    svc = LiteratureEvidenceService(timeout=5.0)
    results = svc.search_europe_pmc("DESeq2 RNA-seq differential expression", limit=2)
    assert isinstance(results, list)
    if results:
        first = results[0]
        assert isinstance(first, MethodologicalEvidence)
        assert first.title


def test_search_europe_pmc_parses_mocked_response(monkeypatch):
    from unittest.mock import Mock

    import omics_assistant.governance.literature as lit_module

    fake_resp = Mock(status_code=200)
    fake_resp.json.return_value = {
        "resultList": {
            "result": [
                {
                    "title": "DESeq2 benchmark.",
                    "pmid": "25516281",
                    "doi": "10.1186/s13059-014-0550-8",
                    "pubYear": "2014",
                    "authorString": "Love MI, Huber W",
                    "journalInfo": {"journal": {"title": "Genome Biology"}},
                    "abstractText": "Shrinkage estimation for RNA-seq.",
                }
            ]
        }
    }
    fake_client = Mock()
    fake_client.get.return_value = fake_resp
    fake_client.__enter__ = Mock(return_value=fake_client)
    fake_client.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(lit_module.httpx, "Client", lambda timeout=None: fake_client)

    svc = LiteratureEvidenceService(timeout=5.0)
    results = svc.search_europe_pmc("DESeq2", limit=1)
    assert len(results) == 1
    assert results[0].pmid == "25516281"
    assert results[0].title == "DESeq2 benchmark"
    assert results[0].source == "Genome Biology"
