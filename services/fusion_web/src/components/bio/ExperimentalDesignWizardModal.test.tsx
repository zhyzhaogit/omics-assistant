import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { ExperimentalDesignWizardModal } from './ExperimentalDesignWizardModal';
import { useBiomniStore } from '../../store/useBiomniStore';
import { ApiStatusError, fusionClient } from '../../api/fusionClient';

const csvFile = (id: string, filename: string) => ({
  id,
  filename,
  size: '1 KB',
  type: 'data' as const,
  generatedAt: 'now',
  path: `uploads/${filename}`,
  mimeType: 'text/csv',
});

function fillValidDesign() {
  fireEvent.change(screen.getByLabelText('组学类型'), { target: { value: 'bulk_rna_seq' } });
  fireEvent.change(screen.getByLabelText('计数或特征矩阵'), { target: { value: 'matrix-1' } });
  fireEvent.change(screen.getByLabelText('样本元数据'), { target: { value: 'metadata-1' } });
  fireEvent.change(screen.getByLabelText('分组列名'), { target: { value: 'condition' } });
  fireEvent.change(screen.getByLabelText('检验组原始值'), { target: { value: 'treated' } });
  fireEvent.change(screen.getByLabelText('参照组原始值'), { target: { value: 'control' } });
}

describe('ExperimentalDesignWizardModal', () => {
  const onClose = vi.fn();
  const submitMessage = vi.fn(async (_message, _design, onAccepted?: () => void) => { onAccepted?.(); });

  beforeEach(() => {
    vi.restoreAllMocks();
    vi.clearAllMocks();
    useBiomniStore.setState({
      activeProjectId: 'project-1',
      activeSessionId: 'session-1',
      cloudFiles: [csvFile('matrix-1', 'counts.csv'), csvFile('metadata-1', 'metadata.csv')],
      composerDraft: '',
      governance: null,
      isStreaming: false,
      submitMessage,
    });
  });

  it('shows only uploaded CSV inputs and makes no inferred design claims', () => {
    render(<ExperimentalDesignWizardModal isOpen onClose={onClose} />);

    expect(screen.getByRole('heading', { name: '确认分组比较设计' })).toBeInTheDocument();
    expect(screen.getAllByText('counts.csv')).toHaveLength(2);
    expect(screen.getAllByText('metadata.csv')).toHaveLength(2);
    expect(screen.queryByText(/GSE52778|自动推断|双引擎|预载/)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: '确认并开始分析' })).toBeDisabled();
  });

  it('submits exact selected input IDs and explicit roles without guessing', async () => {
    useBiomniStore.setState({ composerDraft: '请比较 treated 和 control，并输出可复现结果。' });
    render(<ExperimentalDesignWizardModal isOpen onClose={onClose} />);

    fireEvent.change(screen.getByLabelText('组学类型'), { target: { value: 'bulk_rna_seq' } });
    fireEvent.change(screen.getByLabelText('计数或特征矩阵'), { target: { value: 'matrix-1' } });
    fireEvent.change(screen.getByLabelText('样本元数据'), { target: { value: 'metadata-1' } });
    fireEvent.change(screen.getByLabelText('分组列名'), { target: { value: 'dex' } });
    fireEvent.change(screen.getByLabelText('检验组原始值'), { target: { value: 'trt' } });
    fireEvent.change(screen.getByLabelText('参照组原始值'), { target: { value: 'untrt' } });
    fireEvent.change(screen.getByLabelText('个体或配对列（可选）'), { target: { value: 'donor_id' } });
    fireEvent.change(screen.getByLabelText('其他协变量（可选）'), { target: { value: 'batch, sex' } });

    fireEvent.click(screen.getByRole('button', { name: '确认并开始分析' }));

    await waitFor(() => expect(submitMessage).toHaveBeenCalledOnce());
    expect(submitMessage.mock.calls[0][0]).toBe('请比较 treated 和 control，并输出可复现结果。');
    expect(submitMessage.mock.calls[0][1]).toEqual({
      modality: 'bulk_rna_seq',
      matrix_file_id: 'matrix-1',
      metadata_file_id: 'metadata-1',
      condition_col: 'dex',
      contrast: ['trt', 'untrt'],
      subject_col: 'donor_id',
      covariates: ['batch', 'sex', 'donor_id'],
    });
    expect(onClose).toHaveBeenCalledOnce();
  });

  it('previews metadata and proposes a binary comparison without requiring manual typing', async () => {
    vi.spyOn(fusionClient, 'previewFile').mockResolvedValue({
      kind: 'table',
      columns: ['sample', 'condition', 'batch'],
      rows: [
        ['ctrl-1', 'control', '1'],
        ['ctrl-2', 'control', '2'],
        ['trt-1', 'treated', '1'],
        ['trt-2', 'treated', '2'],
      ],
    });
    render(<ExperimentalDesignWizardModal isOpen onClose={onClose} />);
    fireEvent.change(screen.getByLabelText('计数或特征矩阵'), { target: { value: 'matrix-1' } });
    fireEvent.change(screen.getByLabelText('样本元数据'), { target: { value: 'metadata-1' } });

    await waitFor(() => expect(screen.getByLabelText('分组列名')).toHaveValue('condition'));
    expect(screen.getByLabelText('检验组原始值')).toHaveValue('treated');
    expect(screen.getByLabelText('参照组原始值')).toHaveValue('control');
    expect(screen.getByRole('button', { name: '确认并开始分析' })).not.toBeDisabled();
  });

  it('rejects reused inputs, equal contrast levels, and the condition column as a covariate', () => {
    render(<ExperimentalDesignWizardModal isOpen onClose={onClose} />);

    fireEvent.change(screen.getByLabelText('组学类型'), { target: { value: 'bulk_rna_seq' } });
    fireEvent.change(screen.getByLabelText('计数或特征矩阵'), { target: { value: 'matrix-1' } });
    fireEvent.change(screen.getByLabelText('样本元数据'), { target: { value: 'matrix-1' } });
    fireEvent.change(screen.getByLabelText('分组列名'), { target: { value: 'condition' } });
    fireEvent.change(screen.getByLabelText('检验组原始值'), { target: { value: 'treated' } });
    fireEvent.change(screen.getByLabelText('参照组原始值'), { target: { value: 'treated' } });
    fireEvent.change(screen.getByLabelText('其他协变量（可选）'), { target: { value: 'condition' } });

    fireEvent.click(screen.getByRole('button', { name: '确认并开始分析' }));

    expect(submitMessage).not.toHaveBeenCalled();
    expect(screen.getByRole('alert')).toHaveTextContent('矩阵和元数据必须选择两个不同的文件');

    fireEvent.change(screen.getByLabelText('样本元数据'), { target: { value: 'metadata-1' } });
    fireEvent.change(screen.getByLabelText('分组列名'), { target: { value: 'condition' } });
    fireEvent.change(screen.getByLabelText('检验组原始值'), { target: { value: 'treated' } });
    fireEvent.change(screen.getByLabelText('参照组原始值'), { target: { value: 'treated' } });
    fireEvent.change(screen.getByLabelText('其他协变量（可选）'), { target: { value: 'condition' } });
    fireEvent.click(screen.getByRole('button', { name: '确认并开始分析' }));
    expect(screen.getByRole('alert')).toHaveTextContent('检验组和参照组必须填写两个不同的原始值');

    fireEvent.change(screen.getByLabelText('参照组原始值'), { target: { value: 'control' } });
    fireEvent.click(screen.getByRole('button', { name: '确认并开始分析' }));
    expect(screen.getByRole('alert')).toHaveTextContent('分组列不能同时作为协变量');
    expect(submitMessage).not.toHaveBeenCalled();
  });

  it('resets unsubmitted form values when the active task changes', () => {
    const { rerender } = render(<ExperimentalDesignWizardModal isOpen onClose={onClose} />);
    fireEvent.change(screen.getByLabelText('分组列名'), { target: { value: 'condition' } });
    expect(screen.getByLabelText('分组列名')).toHaveValue('condition');

    useBiomniStore.setState({ activeSessionId: 'session-2' });
    rerender(<ExperimentalDesignWizardModal isOpen onClose={onClose} />);

    expect(screen.getByLabelText('分组列名')).toHaveValue('');
  });

  it('clears a selected input when the same file ID points to changed content', async () => {
    render(<ExperimentalDesignWizardModal isOpen onClose={onClose} />);
    fireEvent.change(screen.getByLabelText('计数或特征矩阵'), { target: { value: 'matrix-1' } });
    fireEvent.change(screen.getByLabelText('分组列名'), { target: { value: 'condition' } });
    expect(screen.getByLabelText('计数或特征矩阵')).toHaveValue('matrix-1');

    useBiomniStore.setState({
      cloudFiles: [
        { ...csvFile('matrix-1', 'counts.csv'), sha256: 'changed-hash' },
        csvFile('metadata-1', 'metadata.csv'),
      ],
    });

    await waitFor(() => expect(screen.getByLabelText('计数或特征矩阵')).toHaveValue(''));
    expect(screen.getByLabelText('分组列名')).toHaveValue('');
  });

  it('clears role fields when the user selects a different input ID', () => {
    useBiomniStore.setState({
      cloudFiles: [
        csvFile('matrix-1', 'counts.csv'),
        csvFile('matrix-2', 'replacement-counts.csv'),
        csvFile('metadata-1', 'metadata.csv'),
      ],
    });
    render(<ExperimentalDesignWizardModal isOpen onClose={onClose} />);
    fireEvent.change(screen.getByLabelText('计数或特征矩阵'), { target: { value: 'matrix-1' } });
    fireEvent.change(screen.getByLabelText('样本元数据'), { target: { value: 'metadata-1' } });
    fireEvent.change(screen.getByLabelText('分组列名'), { target: { value: 'condition' } });
    fireEvent.change(screen.getByLabelText('检验组原始值'), { target: { value: 'treated' } });
    fireEvent.change(screen.getByLabelText('参照组原始值'), { target: { value: 'control' } });
    fireEvent.change(screen.getByLabelText('个体或配对列（可选）'), { target: { value: 'donor' } });
    fireEvent.change(screen.getByLabelText('其他协变量（可选）'), { target: { value: 'batch' } });

    fireEvent.change(screen.getByLabelText('计数或特征矩阵'), { target: { value: 'matrix-2' } });

    expect(screen.getByLabelText('分组列名')).toHaveValue('');
    expect(screen.getByLabelText('检验组原始值')).toHaveValue('');
    expect(screen.getByLabelText('参照组原始值')).toHaveValue('');
    expect(screen.getByLabelText('个体或配对列（可选）')).toHaveValue('');
    expect(screen.getByLabelText('其他协变量（可选）')).toHaveValue('');
  });

  it('blocks confirmation while another analysis is streaming', () => {
    useBiomniStore.setState({ isStreaming: true });
    render(<ExperimentalDesignWizardModal isOpen onClose={onClose} />);
    expect(screen.getByRole('button', { name: '分析进行中' })).toBeDisabled();
  });

  it('keeps the form and exact fields open after a server design rejection, then permits retry', async () => {
    submitMessage.mockRejectedValueOnce(new ApiStatusError(
      'SSE request', new Response('', { status: 422 }), '{"detail":"Unknown condition column"}',
    ));
    render(<ExperimentalDesignWizardModal isOpen onClose={onClose} />);
    fillValidDesign();

    fireEvent.click(screen.getByRole('button', { name: '确认并开始分析' }));

    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('Unknown condition column'));
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByLabelText('分组列名')).toHaveValue('condition');
    expect(screen.getByLabelText('计数或特征矩阵')).toHaveValue('matrix-1');

    submitMessage.mockImplementationOnce(async (_message, _design, onAccepted) => { onAccepted?.(); });
    fireEvent.click(screen.getByRole('button', { name: '确认并开始分析' }));
    await waitFor(() => expect(onClose).toHaveBeenCalledOnce());
  });

  it('closes on acceptance without waiting for the model run to finish', async () => {
    let accept: (() => void) | undefined;
    submitMessage.mockImplementationOnce((_message, _design, onAccepted) => {
      accept = onAccepted;
      return new Promise<void>(() => undefined);
    });
    render(<ExperimentalDesignWizardModal isOpen onClose={onClose} />);
    fillValidDesign();

    fireEvent.click(screen.getByRole('button', { name: '确认并开始分析' }));
    expect(onClose).not.toHaveBeenCalled();

    act(() => accept?.());
    expect(onClose).toHaveBeenCalledOnce();
  });
});
