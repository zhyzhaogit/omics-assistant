import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MolecularValidationStudio } from './MolecularValidationStudio';

describe('MolecularValidationStudio', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    Object.assign(navigator, {
      clipboard: {
        writeText: vi.fn().mockResolvedValue(undefined),
      },
    });
  });

  it('renders correctly with default CRISPLD2 target and MIQE specs', () => {
    render(<MolecularValidationStudio />);

    expect(screen.getByTestId('molecular-validation-studio')).toBeInTheDocument();
    expect(screen.getByText(/湿实验分子验证向导与引物设计看板/i)).toBeInTheDocument();
    expect(screen.getAllByText('CRISPLD2').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('NM_031476.4')).toBeInTheDocument();
    expect(screen.getByText('CAAGATCGGTTGTGCTGTGA')).toBeInTheDocument();
    expect(screen.getByText('CTCCCAAACTTCTCCCCAGA')).toBeInTheDocument();
    expect(screen.getByText('114 bp')).toBeInTheDocument();
    expect(screen.getByText(/已跨外显子连接区/i)).toBeInTheDocument();
  });

  it('switches target gene when clicking on gene chips', () => {
    const onSelectGeneMock = vi.fn();
    render(<MolecularValidationStudio onSelectGene={onSelectGeneMock} />);

    const duspChip = screen.getByTestId('target-gene-chip-DUSP1');
    fireEvent.click(duspChip);

    expect(onSelectGeneMock).toHaveBeenCalledWith('DUSP1');
    expect(screen.getByText('NM_004417.4')).toBeInTheDocument();
    expect(screen.getByText('AGTACCCCACTCTACGATCAG')).toBeInTheDocument();
    expect(screen.getByText('128 bp')).toBeInTheDocument();
  });

  it('filters targets by regulation category', () => {
    render(<MolecularValidationStudio />);

    // Filter by Downregulated
    fireEvent.click(screen.getByRole('button', { name: /显著下调/i }));
    expect(screen.getByTestId('target-gene-chip-COL1A1')).toBeInTheDocument();
    expect(screen.getByTestId('target-gene-chip-VCAM1')).toBeInTheDocument();
    expect(screen.queryByTestId('target-gene-chip-CRISPLD2')).not.toBeInTheDocument();

    // Filter by Housekeeping Control
    fireEvent.click(screen.getByRole('button', { name: /管家内参/i }));
    expect(screen.getByTestId('target-gene-chip-GAPDH')).toBeInTheDocument();
    expect(screen.getByTestId('target-gene-chip-ACTB')).toBeInTheDocument();
    expect(screen.queryByTestId('target-gene-chip-COL1A1')).not.toBeInTheDocument();
  });

  it('filters targets using search input', () => {
    render(<MolecularValidationStudio />);

    const searchInput = screen.getByPlaceholderText('搜索基因 / 靶点...');
    fireEvent.change(searchInput, { target: { value: 'ZBTB' } });

    expect(screen.getByTestId('target-gene-chip-ZBTB16')).toBeInTheDocument();
    expect(screen.queryByTestId('target-gene-chip-CRISPLD2')).not.toBeInTheDocument();
  });

  it('copies primer sequence to clipboard on click', async () => {
    render(<MolecularValidationStudio initialTargetGene="CRISPLD2" />);

    const copyFwdBtn = screen.getByTestId('copy-fwd-CRISPLD2');
    fireEvent.click(copyFwdBtn);

    expect(navigator.clipboard.writeText).toHaveBeenCalledWith('CAAGATCGGTTGTGCTGTGA');
    await waitFor(() => {
      expect(screen.getByText('已复制')).toBeInTheDocument();
    });
  });

  it('calculates master mix volumes dynamically when inputs change', () => {
    render(<MolecularValidationStudio />);

    // Default: 8 samples, 3 replicates = 24 reactions. With 10% loss overhead = 27 reactions.
    // 2x Mix: 27 * 10 = 270.0 uL
    expect(screen.getByText('270.0 μL')).toBeInTheDocument();

    // Change sample count to 4 (4 * 3 = 12 reactions. With 10% loss = 14 reactions -> 140.0 uL)
    const inputs = screen.getAllByRole('spinbutton');
    const sampleInput = inputs[0];
    fireEvent.change(sampleInput, { target: { value: '4' } });

    expect(screen.getByText('140.0 μL')).toBeInTheDocument();
  });

  it('copies full primer order table TSV to clipboard', async () => {
    render(<MolecularValidationStudio />);

    const copyOrderBtn = screen.getByTestId('copy-primers-order-btn');
    fireEvent.click(copyOrderBtn);

    expect(navigator.clipboard.writeText).toHaveBeenCalled();
    const calledWith = (navigator.clipboard.writeText as any).mock.calls[0][0];
    expect(calledWith).toContain("Gene	Primer Name	Sequence (5'->3')");
    expect(calledWith).toContain('CRISPLD2	CRISPLD2-qF	CAAGATCGGTTGTGCTGTGA');
  });
});
