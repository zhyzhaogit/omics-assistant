import { describe, it, expect, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { ResearchContractCard } from './ResearchContractCard';
import { useBiomniStore } from '../../store/useBiomniStore';

describe('ResearchContractCard with Critic and Brief', () => {
  beforeEach(() => {
    useBiomniStore.setState({
      locale: 'zh',
      governance: {
        contract: {
          session_id: 'sess-test',
          primary_question: 'RNA-seq differential expression in treated cardiomyocytes',
          study_type: 'observational',
          modality: 'bulk_rna_seq',
          inference_level: 'observational_association',
          forbidden_claim_types: ['direct_causation'],
        },
        manifest: null,
        validation_results: [
          {
            gate_type: 'statistical',
            check_name: 'biological_replication',
            passed: true,
            severity: 'INFO',
            message: 'Replication satisfied',
          },
        ],
        claims: [
          {
            claim_id: 'CLAIM-1',
            statement: '13 DEGs detected between treated and control.',
            claim_type: 'differential_expression',
            confidence: 'high',
            effect_summary: {
              jaccard_index: 0.857,
              pearson_r: 0.94,
              arbitration_status: 'HIGH_CONCORDANCE',
            },
            limitations: ['Observational only'],
            allowed_inference: 'association',
          },
        ],
        critic_review: {
          review_id: 'rev-01',
          session_id: 'sess-test',
          verdict: 'APPROVED',
          summary: 'Adversarial review passed with high confidence.',
          risk_score: 0.12,
          findings: [
            {
              finding_id: 'find-01',
              severity: 'LOW',
              category: 'BORDERLINE_CALL',
              target_gene_or_claim: 'Borderline DEGs',
              description: 'Gene_07 is near fold-change threshold.',
              recommendation: 'Perform sensitivity check.',
            },
          ],
        },
        research_brief: {
          brief_id: 'brief-01',
          session_id: 'sess-test',
          title: 'Research Brief Title',
          research_question: 'Question text',
          modality: 'bulk_rna_seq',
          background_summary: 'Transcriptomic background statement.',
          methodological_recommendations: ['Empirical Bayes shrinkage recommended.'],
          biological_prior_hypotheses: ['Hypothesis: treated cardiomyocytes exhibit reprogramming.'],
          key_citations: [
            {
              source: 'PubMed',
              citation_id: 'PMID:25516281',
              title: 'Love et al. DESeq2',
              authors: ['Love MI'],
              year: 2014,
            },
          ],
          risk_assessment: 'LOW',
        },
      },
    });
  });

  it('renders research contract, critic review, and research brief cards', () => {
    render(<ResearchContractCard />);

    // Contract Header & Dual Engine Banner
    expect(screen.getByText('科研契约与验证门禁')).toBeInTheDocument();
    expect(screen.getByText('双引擎共识仲裁 (PyDESeq2 + edgeR)')).toBeInTheDocument();

    // Critic Review
    expect(screen.getByTestId('critic-review-card')).toBeInTheDocument();
    expect(screen.getByText('科学评议与对抗审查 (Critic Agent)')).toBeInTheDocument();
    expect(screen.getByText(/评议通过 · APPROVED/)).toBeInTheDocument();
    expect(screen.getByText('Adversarial review passed with high confidence.')).toBeInTheDocument();
    expect(screen.getByText('Gene_07 is near fold-change threshold.')).toBeInTheDocument();

    // Research Brief
    expect(screen.getByTestId('research-brief-card')).toBeInTheDocument();
    expect(screen.getByText('科研文献与先验简报 (Evidence Agent)')).toBeInTheDocument();
    expect(screen.getByText(/设计风险: LOW/)).toBeInTheDocument();
    expect(screen.getByText('Transcriptomic background statement.')).toBeInTheDocument();

    // Expand Brief
    const expandButtons = screen.getAllByRole('button');
    // Click brief expand button to see recommendations and citations
    const briefExpandBtn = screen.getByTestId('research-brief-card').querySelector('button');
    if (briefExpandBtn) {
      fireEvent.click(briefExpandBtn);
      expect(screen.getByText('Empirical Bayes shrinkage recommended.')).toBeInTheDocument();
      expect(screen.getByText('Love et al. DESeq2')).toBeInTheDocument();
    }
  });
});
