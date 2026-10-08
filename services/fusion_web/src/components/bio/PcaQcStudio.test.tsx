import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, within } from '@testing-library/react';
import { PcaQcStudio } from './PcaQcStudio';

describe('PcaQcStudio', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('renders PCA studio container and quality control scorecards', () => {
    render(<PcaQcStudio />);

    expect(screen.getByTestId('pca-studio')).toBeInTheDocument();
    expect(screen.getByText(/样本主成分分析与配对转录组位移质控/i)).toBeInTheDocument();
    expect(screen.getByText(/QC PASS · 解释方差 53.7%/i)).toBeInTheDocument();
    expect(screen.getByText(/PASS \(优秀\)/i)).toBeInTheDocument();
    expect(screen.getAllByText(/27.2% 方差/i).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/26.5% 方差/i).length).toBeGreaterThan(0);
  });

  it('renders export buttons and triggers downloads on click', () => {
    const createElementSpy = vi.spyOn(document, 'createElement');
    render(<PcaQcStudio />);

    const exportCsvBtn = screen.getByTestId('pca-export-csv-btn');
    expect(exportCsvBtn).toBeInTheDocument();
    fireEvent.click(exportCsvBtn);
    expect(createElementSpy).toHaveBeenCalledWith('a');

    const exportSvgBtn = screen.getByTestId('pca-export-svg-btn');
    expect(exportSvgBtn).toBeInTheDocument();
    fireEvent.click(exportSvgBtn);
    expect(createElementSpy).toHaveBeenCalledWith('a');
  });

  it('filters by donor and highlights corresponding sample and trajectory', () => {
    render(<PcaQcStudio />);

    const donorN61Btn = screen.getByTestId('pca-donor-filter-N61311');
    fireEvent.click(donorN61Btn);

    // Inspector card should update to show donor N61311
    const inspectorCard = screen.getByTestId('pca-inspector-card');
    expect(inspectorCard).toBeInTheDocument();
    expect(within(inspectorCard).getAllByText(/N61311/i).length).toBeGreaterThan(0);
    expect(within(inspectorCard).getByText(/ΔPC1 \(主药效位移\):/i)).toBeInTheDocument();
  });

  it('updates inspector when clicking on a sample point', () => {
    render(<PcaQcStudio />);

    const samplePoint = screen.getByTestId('pca-sample-point-SRR1039512');
    fireEvent.click(samplePoint);

    // SRR1039512 belongs to donor N052611
    const inspectorCard = screen.getByTestId('pca-inspector-card');
    expect(inspectorCard).toBeInTheDocument();
    expect(within(inspectorCard).getAllByText(/N052611/i).length).toBeGreaterThan(0);
  });

  it('toggles trajectories and sample labels checkboxes', () => {
    render(<PcaQcStudio />);

    const trajectoryCheckbox = screen.getByLabelText(/显示位移轨迹/i) as HTMLInputElement;
    expect(trajectoryCheckbox.checked).toBe(true);
    fireEvent.click(trajectoryCheckbox);
    expect(trajectoryCheckbox.checked).toBe(false);

    const labelsCheckbox = screen.getByLabelText(/样本编号标签/i) as HTMLInputElement;
    expect(labelsCheckbox.checked).toBe(true);
    fireEvent.click(labelsCheckbox);
    expect(labelsCheckbox.checked).toBe(false);
  });
});
