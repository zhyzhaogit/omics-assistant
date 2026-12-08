import { describe, it, expect, beforeEach, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { OnboardingGuide } from './OnboardingGuide';
import { useOmicsStore } from '../../store/useOmicsStore';

describe('OnboardingGuide', () => {
  const originalState = useOmicsStore.getInitialState();

  beforeEach(() => {
    vi.restoreAllMocks();
    useOmicsStore.setState({
      ...originalState,
      messages: [],
      composerDraft: '',
      locale: 'zh',
      isLoadingExample: false,
      isStreaming: false,
    });
  });

  it('renders quick start header and 6 templates when messages are empty', () => {
    render(<OnboardingGuide />);
    expect(screen.getByTestId('onboarding-guide')).toBeInTheDocument();
    expect(screen.getByText('快速开始')).toBeInTheDocument();
    expect(screen.getByText('Bulk RNA-seq 差异表达 (DESeq2)')).toBeInTheDocument();
    expect(screen.getByText('单细胞 RNA-seq 聚类 (Scanpy)')).toBeInTheDocument();
    expect(screen.getByText('临床队列生存分析 (Kaplan-Meier)')).toBeInTheDocument();
    expect(screen.getByText('CRISPR 靶点与引物设计')).toBeInTheDocument();
    expect(screen.getByText('AI 制药：RDKit 成药性与靶点筛选')).toBeInTheDocument();
    expect(screen.getByText('实验设计与数据质量核对')).toBeInTheDocument();
  });

  it('does not render when there are existing messages in session', () => {
    useOmicsStore.setState({
      messages: [
        { id: 'msg-1', role: 'user', content: 'Hello' },
      ],
    });
    const { container } = render(<OnboardingGuide />);
    expect(container).toBeEmptyDOMElement();
  });

  it('fills composerDraft with template prompt on template click', () => {
    render(<OnboardingGuide />);
    const deseq2Button = screen.getByText('Bulk RNA-seq 差异表达 (DESeq2)');
    fireEvent.click(deseq2Button);

    const draft = useOmicsStore.getState().composerDraft;
    expect(draft).toContain('Bulk RNA-seq 的 DESeq2 差异表达分析');
  });

  it('renders English templates when locale is en', () => {
    useOmicsStore.setState({ locale: 'en' });
    render(<OnboardingGuide />);
    expect(screen.getByText('Quick Start')).toBeInTheDocument();
    expect(screen.getByText('Bulk RNA-seq DE Analysis (DESeq2)')).toBeInTheDocument();
    expect(screen.getByText('AI Pharma: RDKit & ChEMBL Screening')).toBeInTheDocument();
    expect(screen.getByText('Study Design & Data Quality Audit')).toBeInTheDocument();
  });

  it('dismisses guide and sets hasSeenOnboarding when close button is clicked', () => {
    render(<OnboardingGuide />);
    const closeButton = screen.getByLabelText('关闭结果预览');
    fireEvent.click(closeButton);
    expect(useOmicsStore.getState().hasSeenOnboarding).toBe(true);
    expect(screen.queryByTestId('onboarding-guide')).not.toBeInTheDocument();
  });

  it('renders primary featured rna_seq_mini one-click card and calls loadExampleAndRun on click', () => {
    const loadExampleAndRunMock = vi.fn().mockResolvedValue(undefined);
    useOmicsStore.setState({ loadExampleAndRun: loadExampleAndRunMock });

    render(<OnboardingGuide />);
    const card = screen.getByTestId('onboarding-rna-seq-mini-card');
    expect(card).toBeInTheDocument();
    expect(card).toHaveTextContent('一键载入 rna_seq_mini 示例数据并运行差异表达与火山图');
    expect(card).toHaveTextContent('counts.csv + metadata.csv');

    fireEvent.click(card);
    expect(loadExampleAndRunMock).toHaveBeenCalledTimes(1);
    expect(loadExampleAndRunMock).toHaveBeenCalledWith('rna_seq_mini');
  });

  it('disables rna_seq_mini card and shows loading label while example is loading', () => {
    const loadExampleAndRunMock = vi.fn();
    useOmicsStore.setState({
      isLoadingExample: true,
      loadExampleAndRun: loadExampleAndRunMock,
    });

    render(<OnboardingGuide />);
    const card = screen.getByTestId('onboarding-rna-seq-mini-card');
    expect(card).toBeDisabled();
    expect(card).toHaveTextContent('正在载入示例…');
    fireEvent.click(card);
    expect(loadExampleAndRunMock).not.toHaveBeenCalled();
  });
});
