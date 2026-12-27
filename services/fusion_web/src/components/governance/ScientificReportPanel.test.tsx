import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { hasScientificReportEvidence, ScientificReportPanel } from './ScientificReportPanel';
import { useOmicsStore } from '../../store/useOmicsStore';
import { fusionClient, type ValidationPrimerTarget } from '../../api/fusionClient';
import { useUiStore } from '../../store/uiStore';

describe('ScientificReportPanel', () => {
  const originalLoadReport = useOmicsStore.getState().loadScientificReport;
  const originalPreviewByName = useOmicsStore.getState().previewArtifactByName;
  const originalSubmitSignoff = useOmicsStore.getState().submitScientistSignoff;
  const originalExportDossier = useOmicsStore.getState().exportDossier;

  beforeEach(() => {
    vi.spyOn(fusionClient, 'getValidationPrimers').mockResolvedValue({
      query: '',
      status: 'NOT_RUN',
      total: 0,
      source: null,
      targets: [],
    });
    useUiStore.setState({ toasts: [], isScientificReportOpen: false, scientificReportRunId: undefined });
    useOmicsStore.setState({
      locale: 'zh',
      activeSessionId: 'session-gov-1',
      runs: [],
      loadScientificReport: vi.fn().mockResolvedValue(null),
      scientificReport: {
        report_id: 'rep-1',
        run_id: 'run-gov-1',
        session_id: 'session-gov-1',
        title: 'RNA-seq Differential Expression Report',
        abstract: 'DESeq2 identified 42 significant DEGs with sample-size caveats.',
        markdown_content: '## Methods\n\nPyDESeq2 Wald test with BH-FDR control.',
        signoff: null,
        generated_at: '2026-12-08T10:00:00Z',
      },
      isLoadingScientificReport: false,
      governance: {
        analysis_run_id: 'run-gov-1',
        contract: {
          primary_question: '│ Identify DEGs between treated and control samples',
          modality: 'bulk_rna_seq',
          comparison: 'treated_vs_control',
          inference_level: 'exploratory',
        },
        manifest: {
          sample_count: 6,
          feature_count: 20,
          groups: { control: 3, treated: 3 },
          file_hashes: {
            'de_results.csv': '56acc59d6358ea9dccefbbdcea588223',
            'volcano_plot.png': '02ccfbc024424e69daf700e9bfde2bcb',
          },
        },
        validation_results: [
          {
            gate_type: 'statistical',
            check_name: 'biological_replication',
            passed: false,
            severity: 'WARN',
            message: 'Minimum 3 replicates recommended; observed 2.',
          },
          {
            gate_type: 'computational',
            check_name: 'count_matrix_integrity',
            passed: true,
            severity: 'INFO',
            message: 'Non-negative integer counts verified.',
          },
          {
            gate_type: 'statistical',
            check_name: 'dual_engine_consensus_concordance',
            passed: false,
            severity: 'INFO',
            message: 'Dual-engine consensus was not run.',
            details: { status: 'NOT_RUN' },
          },
        ],
        claims: [
          {
            claim_id: 'claim-1',
            statement: '42 DEGs passed padj < 0.05.',
            claim_type: 'differential_expression',
            status: 'provisional',
            confidence: 'moderate',
            supporting_artifacts: ['de_results.csv'],
            effect_summary: { total_degs: 42 },
            limitations: ['Small sample size (n=2 per group).'],
            allowed_inference: 'association',
          },
        ],
        critic_review: {
          review_id: 'rev-1',
          verdict: 'APPROVED_WITH_WARNINGS',
          summary: 'Results are consistent but underpowered.',
          findings: [
            {
              finding_id: 'f-1',
              severity: 'MODERATE',
              category: 'power',
              target_gene_or_claim: 'Replicate count',
              description: 'Low replicate count reduces sensitivity.',
              recommendation: 'Validate top hits by qPCR.',
            },
          ],
          risk_score: 0.4,
        },
        signoff: null,
      },
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    useOmicsStore.setState({
      loadScientificReport: originalLoadReport,
      previewArtifactByName: originalPreviewByName,
      submitScientistSignoff: originalSubmitSignoff,
      exportDossier: originalExportDossier,
      scientificReport: null,
      governance: null,
    });
  });

  it('labels the report source and distinguishes missing, invalid and unavailable records', async () => {
    useOmicsStore.setState({ runs: [{ id: 'run-gov-1', status: 'completed', useDemoCohort: true }] });
    render(<ScientificReportPanel onBack={vi.fn()} />);
    expect(screen.getByText(/演示报告/)).toBeVisible();
    expect(await screen.findByText('本会话未记录验证候选项。')).toBeVisible();

    vi.mocked(fusionClient.getValidationPrimers)
      .mockResolvedValueOnce({ query: '', status: 'INVALID', total: 0, targets: [] })
      .mockRejectedValueOnce(new Error('offline'));
    fireEvent.click(screen.getByTestId('scientific-report-refresh'));
    expect(await screen.findByText('验证记录无效或格式不受支持。')).toBeVisible();
    fireEvent.click(screen.getByTestId('scientific-report-refresh'));
    expect(await screen.findByText(/无法加载会话验证记录/)).toBeVisible();
  });

  it('reviews session records without asserting validation or carrying them into another session', async () => {
    const record = { gene: 'GENE_1', refseq_accession: 'REF_1', status: 'READY' } as ValidationPrimerTarget;
    vi.mocked(fusionClient.getValidationPrimers)
      .mockResolvedValueOnce({
        query: '',
        status: 'READY',
        total: 1,
        targets: [record],
        source: 'validation_primers.json',
      })
      .mockResolvedValueOnce({ query: '', status: 'NOT_FOUND', total: 0, targets: [] });
    render(<ScientificReportPanel onBack={vi.fn()} />);
    expect(await screen.findByText('GENE_1')).toBeVisible();
    const review = screen.getByTestId('report-validation-review');
    expect(review).toHaveTextContent('实验验证状态未确认');
    expect(review).toHaveTextContent('REF_1');
    expect(review).not.toHaveTextContent(/READY|Tm|°C|bp/);
    act(() => useOmicsStore.setState({ activeSessionId: 'session-gov-2' }));
    expect(screen.queryByText('GENE_1')).toBeNull();
    expect(await screen.findByText('未找到匹配的验证候选项。')).toBeVisible();
    expect(screen.queryByTestId('scientist-signoff-form')).toBeNull();
  });

  it('renders dataset overview, executed quality checks, provenance ledger, collapsible raw markdown, and review form', () => {
    const loadScientificReport = vi.fn().mockResolvedValue(useOmicsStore.getState().scientificReport);
    const previewArtifactByName = vi.fn().mockResolvedValue(true);
    const onBack = vi.fn();

    useOmicsStore.setState({ loadScientificReport, previewArtifactByName });

    render(<ScientificReportPanel onBack={onBack} />);

    expect(loadScientificReport).toHaveBeenCalledWith('run-gov-1');

    const methodsCard = screen.getByTestId('report-methods-card');
    expect(methodsCard).toHaveTextContent('Identify DEGs between treated and control samples');
    expect(methodsCard).toHaveTextContent('Bulk RNA-seq 转录组');
    expect(screen.getByTestId('report-dataset-summary')).toHaveTextContent('control (3)');
    expect(screen.getByTestId('report-dataset-summary')).toHaveTextContent('treated (3)');

    const gatesCard = screen.getByTestId('report-quality-gates');
    expect(gatesCard).toHaveTextContent('1/2 通过');
    expect(gatesCard).toHaveTextContent('生物学重复数核查');
    expect(gatesCard).not.toHaveTextContent('Dual-engine consensus was not run.');

    fireEvent.click(screen.getByTestId('toggle-not-run-checks'));
    expect(gatesCard).toHaveTextContent('双引擎一致性核验');

    expect(screen.getByTestId('report-caveats-section')).toHaveTextContent('APPROVED_WITH_WARNINGS');
    expect(screen.getByTestId('report-provenance-section')).toHaveTextContent('sha256:56acc59d63');

    const docSection = screen.getByTestId('report-document-section');
    expect(docSection).not.toHaveTextContent('PyDESeq2 Wald test with BH-FDR control.');
    fireEvent.click(screen.getByTestId('toggle-raw-report-markdown'));
    expect(docSection).toHaveTextContent('PyDESeq2 Wald test with BH-FDR control.');

    // Unsigned report renders the review form
    expect(screen.getByTestId('scientist-signoff-section')).toBeInTheDocument();
    expect(screen.getByTestId('scientist-signoff-form')).toBeInTheDocument();
    expect(screen.queryByTestId('scientist-signoff-seal')).not.toBeInTheDocument();

    fireEvent.click(screen.getAllByRole('button', { name: 'de_results.csv' })[0]);
    expect(previewArtifactByName).toHaveBeenCalledWith('de_results.csv', 'run-gov-1');

    fireEvent.click(screen.getByTestId('scientific-report-back-button'));
    expect(onBack).toHaveBeenCalledTimes(1);
  });

  it('clears the review draft when changing runs', async () => {
    const report = useOmicsStore.getState().scientificReport!;
    const { rerender } = render(<ScientificReportPanel onBack={vi.fn()} runId={report.run_id} />);
    await screen.findByText('本会话未记录验证候选项。');
    fireEvent.change(screen.getByTestId('signoff-signer-name'), { target: { value: 'Reviewer' } });
    fireEvent.change(screen.getByTestId('signoff-signer-role'), { target: { value: 'Editor' } });
    fireEvent.change(screen.getByTestId('signoff-decision'), { target: { value: 'REVISION_REQUESTED' } });
    fireEvent.change(screen.getByTestId('signoff-review-notes'), { target: { value: 'Old notes' } });
    expect(screen.getByTestId('signoff-submit-button')).toBeEnabled();

    act(() => useOmicsStore.setState({ scientificReport: { ...report, run_id: 'other' } }));
    rerender(<ScientificReportPanel onBack={vi.fn()} runId="other" />);
    for (const field of ['signer-name', 'signer-role', 'decision', 'review-notes']) {
      expect(screen.getByTestId(`signoff-${field}`)).toHaveValue('');
    }
    expect(screen.getByTestId('signoff-submit-button')).toBeDisabled();
  });

  it('displays a historical review without inferring a role or decision', async () => {
    const report = useOmicsStore.getState().scientificReport!;
    const signoff = {
      run_id: report.run_id,
      session_id: report.session_id,
      signoff_id: 'older',
      signer_name: 'Reviewer',
      signature_hash: 'stored-digest',
      signed_at: '2026-01-01T00:00:00Z',
    };
    useOmicsStore.setState({ scientificReport: { ...report, signoff } });
    render(<ScientificReportPanel onBack={vi.fn()} />);
    await screen.findByText('本会话未记录验证候选项。');
    const review = screen.getByTestId('scientist-signoff-seal');
    expect(review).toHaveTextContent(/未记录.*Reviewer.*未记录/);
    expect(review).toHaveTextContent('stored-digest');
    expect(review).not.toHaveTextContent(/PI|Principal Investigator|APPROVED/);
    expect(screen.queryByTestId('scientist-signoff-form')).toBeNull();
  });

  it('submits an explicit review and shows its digest with dossier export', async () => {
    const loadScientificReport = vi.fn().mockResolvedValue(useOmicsStore.getState().scientificReport);
    const exportDossier = vi.fn().mockResolvedValue(true);
    const signedRecord = {
      signoff_id: 'sig-001',
      run_id: 'run-gov-1',
      session_id: 'session-gov-1',
      signer_name: 'Prof. Elena Rostova',
      signer_role: 'Principal Investigator',
      decision: 'APPROVED_WITH_CAVEATS',
      review_notes: 'Confirm top hits via independent qPCR validation.',
      signature_hash: '9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08',
      signed_at: '2026-12-22T04:00:00Z',
    };
    const submitScientistSignoff = vi.fn().mockImplementation(async () => {
      const currentReport = useOmicsStore.getState().scientificReport!;
      const updatedReport = { ...currentReport, signoff: signedRecord };
      useOmicsStore.setState((state) => ({
        scientificReport: updatedReport,
        governance: state.governance ? { ...state.governance, signoff: signedRecord } : null,
      }));
      return { status: 'ok', signoff: signedRecord, report: updatedReport, warnings: [] };
    });

    useOmicsStore.setState({ loadScientificReport, submitScientistSignoff, exportDossier });

    render(<ScientificReportPanel onBack={vi.fn()} />);

    fireEvent.change(screen.getByTestId('signoff-signer-name'), {
      target: { value: 'Prof. Elena Rostova' },
    });
    expect(screen.getByTestId('signoff-signer-role')).toHaveValue('');
    expect(screen.getByTestId('signoff-decision')).toHaveValue('');
    expect(screen.getByTestId('signoff-submit-button')).toBeDisabled();
    fireEvent.change(screen.getByTestId('signoff-signer-role'), {
      target: { value: 'Principal Investigator' },
    });
    expect(screen.getByTestId('signoff-submit-button')).toBeDisabled();
    fireEvent.change(screen.getByTestId('signoff-decision'), {
      target: { value: 'APPROVED_WITH_CAVEATS' },
    });
    fireEvent.change(screen.getByTestId('signoff-review-notes'), {
      target: { value: 'Confirm top hits via independent qPCR validation.' },
    });
    fireEvent.click(screen.getByTestId('signoff-submit-button'));

    await waitFor(() => {
      expect(submitScientistSignoff).toHaveBeenCalledWith({
        run_id: 'run-gov-1',
        signer_name: 'Prof. Elena Rostova',
        signer_role: 'Principal Investigator',
        decision: 'APPROVED_WITH_CAVEATS',
        review_notes: 'Confirm top hits via independent qPCR validation.',
      });
    });

    const seal = await screen.findByTestId('scientist-signoff-seal');
    expect(seal).toHaveTextContent('Prof. Elena Rostova');
    expect(seal).toHaveTextContent('APPROVED_WITH_CAVEATS');
    expect(screen.getByTestId('signoff-signature-hash')).toHaveTextContent(
      '9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08',
    );

    fireEvent.click(screen.getByTestId('signoff-export-dossier-btn'));
    expect(exportDossier).toHaveBeenCalledWith('run-gov-1');
  });

  it('hides report entry when governance only contains empty unspecified contract and NOT_RUN checks', () => {
    expect(
      hasScientificReportEvidence({
        analysis_run_id: 'run-empty',
        contract: {
          primary_question: 'hello',
          modality: 'unspecified',
        },
        manifest: null,
        validation_results: [
          {
            gate_type: 'computational',
            check_name: 'modality_specific_input_validation',
            passed: false,
            severity: 'INFO',
            message: 'Not run',
            details: { status: 'NOT_RUN' },
          },
        ],
        claims: [],
      }),
    ).toBe(false);
  });

  it('hides empty dataset dimensions row when manifest has 0 samples/features/groups (public API analysis)', () => {
    const loadScientificReport = vi.fn().mockResolvedValue(useOmicsStore.getState().scientificReport);
    useOmicsStore.setState({
      loadScientificReport,
      governance: {
        analysis_run_id: 'run-api-only',
        contract: {
          primary_question: 'Fetch TCGA-LUAD driver mutations from cBioPortal',
          modality: 'unspecified',
          inference_level: 'exploratory',
        },
        manifest: {
          sample_count: 0,
          feature_count: 0,
          groups: {},
          file_hashes: { 'km_tp53.png': 'b563320e0b123456' },
        },
        validation_results: [],
        claims: [],
      },
    });

    render(<ScientificReportPanel onBack={vi.fn()} />);

    expect(screen.queryByTestId('report-dataset-summary')).not.toBeInTheDocument();
    expect(screen.getByTestId('report-provenance-section')).toHaveTextContent('km_tp53.png');
  });
});
