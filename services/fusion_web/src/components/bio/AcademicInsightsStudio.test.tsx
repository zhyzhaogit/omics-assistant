import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, act } from '@testing-library/react';
import { AcademicInsightsStudio } from './AcademicInsightsStudio';

vi.mock('../../store/useBiomniStore', () => ({
  useBiomniStore: (selector: any) =>
    selector({
      setComposerDraft: vi.fn(),
    }),
}));

describe('AcademicInsightsStudio', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('renders executive brief, literature benchmark, and quality assurance gates', () => {
    render(<AcademicInsightsStudio />);

    expect(screen.getByTestId('academic-insights-studio')).toBeInTheDocument();
    expect(screen.getByText(/核心生物学发现与转化医学高管简报/i)).toBeInTheDocument();
    expect(screen.getByText(/权威文献基准校验/i)).toBeInTheDocument();
    expect(screen.getByText(/Himes BE, Jiang X, Wagner P, et al./i)).toBeInTheDocument();
    expect(screen.getByText(/生信实验确定性验证门禁全景/i)).toBeInTheDocument();
    expect(screen.getByText(/门禁 1: 样本质控与配对设计/i)).toBeInTheDocument();
  });

  it('filters landmark targets by regulation category', () => {
    render(<AcademicInsightsStudio />);

    // Filter down-regulated
    const downBtn = screen.getByTestId('insights-filter-down');
    fireEvent.click(downBtn);

    expect(screen.getByTestId('insights-target-card-VCAM1')).toBeInTheDocument();
    expect(screen.queryByTestId('insights-target-card-CRISPLD2')).not.toBeInTheDocument();

    // Filter up-regulated
    const upBtn = screen.getByTestId('insights-filter-up');
    fireEvent.click(upBtn);

    expect(screen.getByTestId('insights-target-card-CRISPLD2')).toBeInTheDocument();
    expect(screen.getByTestId('insights-target-card-DUSP1')).toBeInTheDocument();
    expect(screen.queryByTestId('insights-target-card-VCAM1')).not.toBeInTheDocument();
  });

  it('updates deep dive panel when selecting a target card', () => {
    render(<AcademicInsightsStudio />);

    const vcamCard = screen.getByTestId('insights-target-card-VCAM1');
    fireEvent.click(vcamCard);

    const deepDive = screen.getByTestId('insights-deep-dive-panel');
    expect(deepDive).toBeInTheDocument();
    expect(deepDive).toHaveTextContent('VCAM1');
    expect(deepDive).toHaveTextContent('Vascular Cell Adhesion Molecule 1');
  });

  it('calls onOpenValidation when clicking validate button', () => {
    const onOpenValidation = vi.fn();
    render(<AcademicInsightsStudio onOpenValidation={onOpenValidation} />);

    // Click jump to validation on DUSP1 card
    const validateDuspBtn = screen.getByTestId('insights-jump-validation-DUSP1');
    fireEvent.click(validateDuspBtn);

    expect(onOpenValidation).toHaveBeenCalledWith('DUSP1');
  });

  it('copies executive summary to clipboard', async () => {
    const writeTextMock = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, {
      clipboard: {
        writeText: writeTextMock,
      },
    });

    render(<AcademicInsightsStudio />);

    const copyBtn = screen.getByTestId('insights-copy-summary-btn');
    await act(async () => {
      fireEvent.click(copyBtn);
    });

    expect(writeTextMock).toHaveBeenCalled();
  });

  it('exports markdown report on button click', () => {
    const createElementSpy = vi.spyOn(document, 'createElement');
    render(<AcademicInsightsStudio />);

    const exportBtn = screen.getByTestId('insights-export-md-btn');
    fireEvent.click(exportBtn);

    expect(createElementSpy).toHaveBeenCalledWith('a');
  });
});
