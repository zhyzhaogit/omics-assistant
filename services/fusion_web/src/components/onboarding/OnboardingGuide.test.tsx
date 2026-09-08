import { describe, it, expect, beforeEach } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { OnboardingGuide } from './OnboardingGuide';
import { useBiomniStore } from '../../store/useBiomniStore';

describe('OnboardingGuide', () => {
  beforeEach(() => {
    useBiomniStore.setState({
      messages: [],
      composerDraft: '',
      locale: 'zh',
    });
  });

  it('renders quick start header and 4 templates when messages are empty', () => {
    render(<OnboardingGuide />);
    expect(screen.getByTestId('onboarding-guide')).toBeInTheDocument();
    expect(screen.getByText('快速开始')).toBeInTheDocument();
    expect(screen.getByText('Bulk RNA-seq 差异表达 (DESeq2)')).toBeInTheDocument();
    expect(screen.getByText('单细胞 RNA-seq 聚类 (Scanpy)')).toBeInTheDocument();
    expect(screen.getByText('临床队列生存分析 (Kaplan-Meier)')).toBeInTheDocument();
    expect(screen.getByText('CRISPR 靶点与引物设计')).toBeInTheDocument();
  });

  it('does not render when there are existing messages in session', () => {
    useBiomniStore.setState({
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

    const draft = useBiomniStore.getState().composerDraft;
    expect(draft).toContain('Bulk RNA-seq 的 DESeq2 差异表达分析');
  });

  it('renders English templates when locale is en', () => {
    useBiomniStore.setState({ locale: 'en' });
    render(<OnboardingGuide />);
    expect(screen.getByText('Quick Start')).toBeInTheDocument();
    expect(screen.getByText('Bulk RNA-seq DE Analysis (DESeq2)')).toBeInTheDocument();
  });

  it('dismisses guide and sets hasSeenOnboarding when close button is clicked', () => {
    render(<OnboardingGuide />);
    const closeButton = screen.getByLabelText('关闭结果预览');
    fireEvent.click(closeButton);
    expect(useBiomniStore.getState().hasSeenOnboarding).toBe(true);
    expect(screen.queryByTestId('onboarding-guide')).not.toBeInTheDocument();
  });
});
