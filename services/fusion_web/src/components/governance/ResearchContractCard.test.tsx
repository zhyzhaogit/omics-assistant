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

    // Scientific Report Card (Pending Sign-off)
    expect(screen.getByTestId('scientific-report-card')).toBeInTheDocument();
    expect(screen.getByText(/待科学家签署 · PENDING/)).toBeInTheDocument();
    expect(screen.getByTestId('open-signoff-form-btn')).toBeInTheDocument();
    expect(screen.getByTestId('view-academic-report-btn')).toBeInTheDocument();

    // Expand Brief
    const briefExpandBtn = screen.getByTestId('research-brief-card').querySelector('button');
    if (briefExpandBtn) {
      fireEvent.click(briefExpandBtn);
      expect(screen.getByText('Empirical Bayes shrinkage recommended.')).toBeInTheDocument();
      expect(screen.getByText('Love et al. DESeq2')).toBeInTheDocument();
    }
  });

  it('renders signed state when signoff is present in governance', () => {
    const current = useBiomniStore.getState().governance!;
    useBiomniStore.setState({
      governance: {
        ...current,
        signoff: {
          signoff_id: 'sign-001',
          session_id: 'sess-test',
          signer_name: 'Dr. Principal Investigator',
          signer_role: 'Principal Investigator',
          decision: 'APPROVED_FOR_PUBLICATION',
          review_notes: 'Methodology strictly validated under SEQC protocol.',
          signature_hash: '9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08',
          signed_at: '2026-09-09T16:00:00Z',
        },
      },
    });

    render(<ResearchContractCard />);

    expect(screen.getByTestId('signoff-status-badge')).toHaveTextContent('已签署归档 · SIGNED');
    expect(screen.getByText('Dr. Principal Investigator')).toBeInTheDocument();
    expect(screen.getByText('(Principal Investigator)')).toBeInTheDocument();
    expect(screen.getByText(/Methodology strictly validated under SEQC protocol/)).toBeInTheDocument();
    expect(screen.getByText('9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08')).toBeInTheDocument();
  });

  it('opens sign-off form on button click', () => {
    render(<ResearchContractCard />);

    const openBtn = screen.getByTestId('open-signoff-form-btn');
    fireEvent.click(openBtn);

    expect(screen.getByTestId('signoff-name-input')).toBeInTheDocument();
    expect(screen.getByTestId('signoff-role-select')).toBeInTheDocument();
    expect(screen.getByTestId('signoff-decision-select')).toBeInTheDocument();
    expect(screen.getByTestId('signoff-notes-textarea')).toBeInTheDocument();
    expect(screen.getByTestId('submit-signoff-btn')).toBeInTheDocument();
  });
});
