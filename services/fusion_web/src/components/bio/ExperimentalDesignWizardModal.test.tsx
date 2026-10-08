import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { ExperimentalDesignWizardModal } from './ExperimentalDesignWizardModal';
import { useBiomniStore } from '../../store/useBiomniStore';

describe('ExperimentalDesignWizardModal', () => {
  const onCloseMock = vi.fn();

  beforeEach(() => {
    vi.restoreAllMocks();
    onCloseMock.mockClear();
    useBiomniStore.setState({
      composerDraft: '',
      isStreaming: false,
      submitMessage: vi.fn().mockResolvedValue(undefined),
      uploadCloudFiles: vi.fn().mockResolvedValue(undefined),
    });
  });

  it('renders correctly with default airway samples when open', () => {
    render(<ExperimentalDesignWizardModal isOpen={true} onClose={onCloseMock} />);

    expect(screen.getByText('实验设计与样本分组向导')).toBeInTheDocument();
    expect(screen.getByText('经典气道平滑肌配对转录组')).toBeInTheDocument();
    expect(screen.getByText('SRR1039508')).toBeInTheDocument();
    expect(screen.getByText('SRR1039521')).toBeInTheDocument();
  });

  it('does not render when isOpen is false', () => {
    render(<ExperimentalDesignWizardModal isOpen={false} onClose={onCloseMock} />);
    expect(screen.queryByText('实验设计与样本分组向导')).not.toBeInTheDocument();
  });

  it('allows toggling sample condition', () => {
    render(<ExperimentalDesignWizardModal isOpen={true} onClose={onCloseMock} />);

    const initialControlBtns = screen.getAllByRole('button', { name: /设为 对照组/i });
    expect(initialControlBtns).toHaveLength(4);

    const toggleToTreatedBtns = screen.getAllByRole('button', { name: /设为 处理组/i });
    expect(toggleToTreatedBtns).toHaveLength(4);

    fireEvent.click(toggleToTreatedBtns[0]);

    // Should now have 5 "设为 对照组" buttons and 3 "设为 处理组" buttons
    expect(screen.getAllByRole('button', { name: /设为 对照组/i })).toHaveLength(5);
    expect(screen.getAllByRole('button', { name: /设为 处理组/i })).toHaveLength(3);
  });

  it('switches to custom dataset source and allows uploading a counts matrix file', async () => {
    const uploadCloudFilesMock = vi.fn().mockResolvedValue(undefined);
    useBiomniStore.setState({ uploadCloudFiles: uploadCloudFilesMock });

    render(<ExperimentalDesignWizardModal isOpen={true} onClose={onCloseMock} />);

    // Click custom dataset option
    fireEvent.click(screen.getByText('自定义实验样本矩阵'));
    expect(screen.getByText('上传表达矩阵或样本元数据表')).toBeInTheDocument();

    const fileInput = screen.getByTestId('wizard-matrix-file-input');
    const mockCsv = `gene_id,Sample_Donor1_ctrl,Sample_Donor1_treated,Sample_Donor2_ctrl,Sample_Donor2_treated\nENSG1,10,20,30,40`;
    const file = new File([mockCsv], 'test_counts.csv', { type: 'text/csv' });

    // Mock File.prototype.text
    file.text = () => Promise.resolve(mockCsv);

    fireEvent.change(fileInput, { target: { files: [file] } });

    await waitFor(() => {
      expect(screen.getByText(/已成功解析并挂载矩阵文件：/i)).toBeInTheDocument();
      expect(screen.getByText('Sample_Donor1_ctrl')).toBeInTheDocument();
      expect(screen.getByText('Sample_Donor2_treated')).toBeInTheDocument();
    });

    expect(uploadCloudFilesMock).toHaveBeenCalledTimes(1);
  });

  it('applies design and invokes submitMessage with paired model formula', async () => {
    const submitMessageMock = vi.fn().mockResolvedValue(undefined);
    useBiomniStore.setState({ submitMessage: submitMessageMock });

    render(<ExperimentalDesignWizardModal isOpen={true} onClose={onCloseMock} />);

    const runButton = screen.getByRole('button', { name: /启动双引擎科学分析/i });
    fireEvent.click(runButton);

    expect(onCloseMock).toHaveBeenCalledTimes(1);
    expect(submitMessageMock).toHaveBeenCalledTimes(1);
    const sentPrompt = submitMessageMock.mock.calls[0][0];
    expect(sentPrompt).toContain('~ donor + condition（自身配对设计）');
    expect(sentPrompt).toContain('FDR < 0.05');
  });
});
