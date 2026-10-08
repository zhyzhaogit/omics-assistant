import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { BioWorkbenchModal } from './BioWorkbenchModal';

vi.mock('../../store/useBiomniStore', () => ({
  useBiomniStore: (selector: any) =>
    selector({
      activeSessionId: 'sess-test-bio-workbench',
      exportDossier: vi.fn(),
      isExportingDossier: false,
      setComposerDraft: vi.fn(),
      sessionCache: {},
    }),
}));

describe('BioWorkbenchModal', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('renders modal with default volcano tab', () => {
    render(<BioWorkbenchModal isOpen={true} onClose={vi.fn()} />);

    expect(screen.getByTestId('bio-workbench-modal')).toBeInTheDocument();
    expect(screen.getByText(/生信科研探索与结果看板/i)).toBeInTheDocument();
    expect(screen.getByText(/交互式火山图/i)).toBeInTheDocument();
    expect(screen.getByTestId('volcano-design-primers-btn')).toBeInTheDocument();
  });

  it('navigates to molecular validation tab when clicking design primers button in volcano plot', () => {
    render(<BioWorkbenchModal isOpen={true} onClose={vi.fn()} />);

    const designBtn = screen.getByTestId('volcano-design-primers-btn');
    fireEvent.click(designBtn);

    // Validation studio should now be active
    expect(screen.getByTestId('molecular-validation-studio')).toBeInTheDocument();
    expect(screen.getByText(/湿实验分子验证向导与引物设计看板/i)).toBeInTheDocument();
    expect(screen.getByText('NM_031476.4')).toBeInTheDocument();
  });

  it('navigates to molecular validation tab from DEG table row action', () => {
    render(<BioWorkbenchModal isOpen={true} onClose={vi.fn()} initialTab="table" />);

    expect(screen.getByText(/差异基因数据表/i)).toBeInTheDocument();
    
    // Look for DUSP1 or CRISPLD2 design primer button in table row
    const primerBtn = screen.getByTestId('deg-table-row-primer-CRISPLD2');
    expect(primerBtn).toBeInTheDocument();
    fireEvent.click(primerBtn);

    expect(screen.getByTestId('molecular-validation-studio')).toBeInTheDocument();
    expect(screen.getByText('NM_031476.4')).toBeInTheDocument();
  });

  it('navigates to molecular validation tab from DEG table inspector card', () => {
    render(<BioWorkbenchModal isOpen={true} onClose={vi.fn()} initialTab="table" />);

    // Click on a table row to open inspector
    const row = screen.getByText('CRISPLD2');
    fireEvent.click(row);

    const inspectorBtn = screen.getByTestId('deg-table-design-primers-btn');
    expect(inspectorBtn).toBeInTheDocument();
    fireEvent.click(inspectorBtn);

    expect(screen.getByTestId('molecular-validation-studio')).toBeInTheDocument();
  });

  it('navigates to expression heatmap tab and renders heatmap matrix', () => {
    render(<BioWorkbenchModal isOpen={true} onClose={vi.fn()} />);

    const heatmapTabBtn = screen.getByTestId('tab-heatmap-btn');
    fireEvent.click(heatmapTabBtn);

    expect(screen.getByTestId('expression-heatmap-studio')).toBeInTheDocument();
    expect(screen.getByTestId('heatmap-matrix-container')).toBeInTheDocument();
    expect(screen.getByTestId('heatmap-row-CRISPLD2')).toBeInTheDocument();
  });

  it('navigates to PCA QC tab and renders PCA studio', () => {
    render(<BioWorkbenchModal isOpen={true} onClose={vi.fn()} />);

    const pcaTabBtn = screen.getByTestId('tab-pca-btn');
    fireEvent.click(pcaTabBtn);

    expect(screen.getByTestId('pca-studio')).toBeInTheDocument();
    expect(screen.getByTestId('pca-inspector-card')).toBeInTheDocument();
  });

  it('navigates to insights tab and allows jumping to molecular validation', () => {
    render(<BioWorkbenchModal isOpen={true} onClose={vi.fn()} />);

    const insightsTabBtn = screen.getByTestId('tab-insights-btn');
    fireEvent.click(insightsTabBtn);

    expect(screen.getByTestId('academic-insights-studio')).toBeInTheDocument();
    expect(screen.getByTestId('insights-target-card-DUSP1')).toBeInTheDocument();

    const jumpBtn = screen.getByTestId('insights-jump-validation-DUSP1');
    fireEvent.click(jumpBtn);

    // Should switch to molecular validation tab with DUSP1
    expect(screen.getByTestId('molecular-validation-studio')).toBeInTheDocument();
  });

  it('navigates to figures tab and renders MultiPanelFigureStudio', () => {
    render(<BioWorkbenchModal isOpen={true} onClose={vi.fn()} />);

    const figuresTabBtn = screen.getByTestId('tab-figures-btn');
    fireEvent.click(figuresTabBtn);

    expect(screen.getByTestId('multi-panel-figure-studio')).toBeInTheDocument();
    expect(screen.getByText(/出版级多子图综合图版与汇报中心/i)).toBeInTheDocument();
  });

  it('navigates to dossier tab and renders SingleGeneDossierStudio', () => {
    render(<BioWorkbenchModal isOpen={true} onClose={vi.fn()} />);

    const dossierTabBtn = screen.getByTestId('tab-dossier-btn');
    fireEvent.click(dossierTabBtn);

    expect(screen.getByTestId('single-gene-dossier-studio')).toBeInTheDocument();
    expect(screen.getByTestId('dossier-gene-title')).toHaveTextContent('CRISPLD2');
  });
});
