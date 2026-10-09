import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { ExpressionHeatmapStudio } from './ExpressionHeatmapStudio';

describe('ExpressionHeatmapStudio', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('renders executive summary callout and heatmap container', () => {
    render(<ExpressionHeatmapStudio />);

    expect(screen.getByTestId('expression-heatmap-studio')).toBeInTheDocument();
    expect(screen.getByText(/核心生物学发现/i)).toBeInTheDocument();
    expect(screen.getByTestId('heatmap-matrix-container')).toBeInTheDocument();
    expect(screen.getByTestId('heatmap-row-CRISPLD2')).toBeInTheDocument();
    expect(screen.getByTestId('heatmap-row-VCAM1')).toBeInTheDocument();
  });

  it('filters genes by search input', () => {
    render(<ExpressionHeatmapStudio />);

    const searchInput = screen.getByTestId('heatmap-search-input');
    fireEvent.change(searchInput, { target: { value: 'CRISPLD2' } });

    expect(screen.getByTestId('heatmap-row-CRISPLD2')).toBeInTheDocument();
    expect(screen.queryByTestId('heatmap-row-VCAM1')).not.toBeInTheDocument();
  });

  it('filters genes by regulation (up vs down)', () => {
    render(<ExpressionHeatmapStudio />);

    // Click down-regulated filter
    const downBtn = screen.getByTestId('heatmap-filter-down');
    fireEvent.click(downBtn);

    expect(screen.getByTestId('heatmap-row-VCAM1')).toBeInTheDocument();
    expect(screen.queryByTestId('heatmap-row-KLF15')).not.toBeInTheDocument();

    // Click up-regulated filter
    const upBtn = screen.getByTestId('heatmap-filter-up');
    fireEvent.click(upBtn);

    expect(screen.getByTestId('heatmap-row-KLF15')).toBeInTheDocument();
    expect(screen.queryByTestId('heatmap-row-VCAM1')).not.toBeInTheDocument();
  });

  it('filters genes by landmark flag', () => {
    render(<ExpressionHeatmapStudio />);

    const landmarkBtn = screen.getByTestId('heatmap-filter-landmark');
    fireEvent.click(landmarkBtn);

    // Both CRISPLD2 and VCAM1 are landmarks
    expect(screen.getByTestId('heatmap-row-CRISPLD2')).toBeInTheDocument();
    expect(screen.getByTestId('heatmap-row-VCAM1')).toBeInTheDocument();
  });

  it('switches metric between zscore and log2cpm', () => {
    render(<ExpressionHeatmapStudio />);

    const select = screen.getByTestId('heatmap-metric-select');
    fireEvent.change(select, { target: { value: 'log2cpm' } });

    expect(screen.getByText(/log2\(CPM\+1\) 绝对计数/i)).toBeInTheDocument();
  });

  it('selects gene on row click and calls onSelectGene callback', () => {
    const onSelectGene = vi.fn();
    render(<ExpressionHeatmapStudio onSelectGene={onSelectGene} />);

    const vcamRow = screen.getByTestId('heatmap-row-VCAM1');
    fireEvent.click(vcamRow);

    expect(onSelectGene).toHaveBeenCalledWith('VCAM1');
    expect(screen.getByText(/当前聚焦靶点结果统计：VCAM1/i)).toBeInTheDocument();
  });

  it('exports CSV on button click', () => {
    const createElementSpy = vi.spyOn(document, 'createElement');
    render(<ExpressionHeatmapStudio />);

    const exportBtn = screen.getByTestId('heatmap-export-csv-btn');
    fireEvent.click(exportBtn);

    expect(createElementSpy).toHaveBeenCalledWith('a');
  });
});
