import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { InputConsole } from './InputConsole';
import { useOmicsStore } from '../../store/useOmicsStore';

const originalState = useOmicsStore.getInitialState();
const submit = vi.fn();
const stopStreaming = vi.fn();
const loadTemplates = vi.fn();

beforeEach(() => {
  submit.mockReset();
  stopStreaming.mockReset();
  loadTemplates.mockReset().mockResolvedValue(undefined);
  useOmicsStore.setState({
    ...originalState,
    locale: 'zh',
    messages: [],
    isStreaming: false,
    composerDraft: '',
    composerPrefill: null,
    pendingMessageFiles: [],
    templates: [],
    submitMessage: submit,
    stopStreaming,
    loadTemplates,
  });
});

afterEach(() => {
  cleanup();
  useOmicsStore.setState(originalState);
});

function existingConversation() {
  useOmicsStore.setState({ messages: [
    { id: 'question', role: 'user', content: '请描述这个代谢组丰度矩阵。' },
    { id: 'answer', role: 'assistant', content: '目前只有描述性汇总，没有进行显著性检验。' },
  ] });
}

describe('modality-neutral composer actions', () => {
  it('offers input checking on empty sessions without loading a tutorial dataset or choosing an analysis method', () => {
    render(<InputConsole />);
    expect(screen.queryByText(/GSE52778|气道转录组|哮喘|双引擎/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '检查输入数据' }));
    const composer = screen.getByRole('textbox', { name: '组学助手指令输入框' });
    expect(composer).toHaveFocus();
    expect(composer).toHaveValue(useOmicsStore.getState().composerDraft);
    expect(useOmicsStore.getState().composerDraft).toContain('实际上传');
    expect(useOmicsStore.getState().composerDraft).not.toMatch(/GSE52778|CRISPLD2|DUSP1|COL1A1|PyDESeq2|edgeR/);
    expect(submit).not.toHaveBeenCalled();
  });

  it('hides redundant static starter and multi-turn quick chips once the session already has messages', () => {
    existingConversation();
    render(<InputConsole />);
    for (const label of ['检查输入数据', '核对结果', '整理交付', '讨论下一步']) {
      expect(screen.queryByRole('button', { name: label })).not.toBeInTheDocument();
    }
  });

  it.each([
    ['核对结果', '未执行'],
    ['整理交付', '复现'],
    ['讨论下一步', '不执行'],
  ])('stages %s via / command menu without auto-submitting', (label, evidenceWord) => {
    existingConversation();
    render(<InputConsole />);
    const textbox = screen.getByRole('textbox');
    fireEvent.change(textbox, { target: { value: '/', selectionStart: 1 } });
    expect(screen.getByTestId('slash-template-popover')).toBeInTheDocument();
    fireEvent.mouseDown(screen.getByText(label));
    const draft = useOmicsStore.getState().composerDraft;
    expect(draft).toContain(evidenceWord);
    expect(draft).not.toMatch(/CRISPLD2|COL1A1|DUSP1|气道|地塞米松|显著失调的基因集/);
    expect(submit).not.toHaveBeenCalled();
  });

  it('submits a staged slash template only after the user explicitly presses Enter', () => {
    existingConversation();
    render(<InputConsole />);
    const textbox = screen.getByRole('textbox');
    fireEvent.change(textbox, { target: { value: '/', selectionStart: 1 } });
    fireEvent.mouseDown(screen.getByText('核对结果'));
    expect(submit).not.toHaveBeenCalled();
    const draft = useOmicsStore.getState().composerDraft;
    fireEvent.keyDown(textbox, { key: 'Enter' });
    expect(submit).toHaveBeenCalledOnce();
    expect(submit).toHaveBeenCalledWith(draft);
  });

  it('hides editing shortcuts during execution and keeps Stop available', () => {
    existingConversation();
    useOmicsStore.setState({ isStreaming: true });
    render(<InputConsole />);
    for (const label of ['检查输入数据', '核对结果', '整理交付', '讨论下一步']) {
      expect(screen.queryByRole('button', { name: label })).not.toBeInTheDocument();
    }
    expect(screen.getByRole('button', { name: '停止当前运行' })).toBeInTheDocument();
    expect(submit).not.toHaveBeenCalled();
  });

  it.each(['zh', 'en'] as const)('localizes empty-session chip and built-in slash prompts in %s mode', (locale) => {
    useOmicsStore.setState({ locale });
    render(<InputConsole />);
    fireEvent.click(screen.getByRole('button', { name: locale === 'zh' ? '检查输入数据' : 'Check input data' }));
    expect(useOmicsStore.getState().composerDraft).toContain(locale === 'zh' ? '实际上传' : 'uploaded');
    act(() => { existingConversation(); useOmicsStore.setState({ composerDraft: '' }); });
    const textbox = screen.getByRole('textbox');
    const prompts: string[] = [];
    for (const [label, token] of locale === 'zh'
      ? [['核对结果', '标明未执行'], ['整理交付', '缺少的文件'], ['讨论下一步', '不执行新的分析']]
      : [['Review results', 'not run'], ['Organize delivery', 'missing files'], ['Discuss next steps', 'do not execute new analyses']]) {
      fireEvent.change(textbox, { target: { value: '/', selectionStart: 1 } });
      fireEvent.mouseDown(screen.getByText(label));
      const draft = useOmicsStore.getState().composerDraft;
      expect(draft).toContain(token);
      prompts.push(draft);
      if (locale === 'zh') expect(draft).toMatch(/[\u4e00-\u9fff]/);
      else expect(draft).not.toMatch(/[\u4e00-\u9fff]/);
    }
    expect(new Set(prompts).size).toBe(3);
    expect(submit).not.toHaveBeenCalled();
  });

  it.each([
    ['CSV', ['uploads/counts.csv', 'uploads/metadata.csv']],
    ['TSV', ['uploads/counts.tsv', 'uploads/metadata.tsv']],
    ['h5ad', ['uploads/reference.h5ad', 'uploads/query.h5ad']],
  ])('submits a first analysis request with two %s inputs directly to the store', (_kind, attachments) => {
    const prompt = '请比较 treated 和 control，并先读取实际数据确认分组。';
    useOmicsStore.setState({
      composerDraft: prompt,
      pendingMessageFiles: attachments,
    });
    render(<InputConsole />);

    fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Enter' });

    expect(submit).toHaveBeenCalledOnce();
    expect(submit).toHaveBeenCalledWith(prompt);
    expect(screen.queryByTestId('design-wizard-modal')).not.toBeInTheDocument();
  });

  it('submits a non-analysis conversation with two attachments without opening a dialog', () => {
    const prompt = '请告诉我你能否读取这两个附件；暂时不要分析。';
    useOmicsStore.setState({
      composerDraft: prompt,
      pendingMessageFiles: ['uploads/notes.txt', 'uploads/protocol.pdf'],
    });
    render(<InputConsole />);

    fireEvent.click(screen.getByRole('button', { name: '发送' }));

    expect(submit).toHaveBeenCalledOnce();
    expect(submit).toHaveBeenCalledWith(prompt);
    expect(screen.queryByTestId('design-wizard-modal')).not.toBeInTheDocument();
  });

  it('keeps Stop behavior and ignores Enter while a run is streaming', () => {
    useOmicsStore.setState({
      composerDraft: '不要覆盖这个草稿',
      isStreaming: true,
    });
    render(<InputConsole />);

    fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Enter' });
    expect(submit).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: '停止当前运行' }));
    expect(stopStreaming).toHaveBeenCalledOnce();
  });

  it('shows immediate stopping state and disables Stop button while waiting for cancellation', () => {
    useOmicsStore.setState({
      isStreaming: true,
      statusText: '正在停止，等待执行结束确认',
    });
    render(<InputConsole />);

    const stopBtn = screen.getByRole('button', { name: '停止当前运行' });
    expect(stopBtn).toBeDisabled();
    expect(stopBtn).toHaveTextContent('正在停止…');
    expect(screen.getByTestId('composer-stopping-notice')).toHaveTextContent(
      '正在安全终止运行并重置执行环境…',
    );
  });
});
