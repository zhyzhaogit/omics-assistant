import { describe, it, expect, beforeEach } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { OnboardingGuide } from './OnboardingGuide';
import { useOmicsStore } from '../../store/useOmicsStore';

describe('OnboardingGuide', () => {
  beforeEach(() => {
    useOmicsStore.setState({
      messages: [],
      composerDraft: '',
      locale: 'zh',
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
});
