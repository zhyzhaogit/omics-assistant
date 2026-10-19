import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { InputConsole } from './InputConsole';
import { useBiomniStore } from '../../store/useBiomniStore';

const originalState = useBiomniStore.getInitialState();
const submit = vi.fn();

beforeEach(() => {
  submit.mockReset();
  useBiomniStore.setState({
    ...originalState,
    locale: 'zh',
    messages: [],
    isStreaming: false,
    composerDraft: '',
    pendingMessageFiles: [],
    submitMessage: submit,
  });
});

afterEach(() => {
  cleanup();
  useBiomniStore.setState(originalState);
});

function existingConversation() {
  useBiomniStore.setState({ messages: [
    { id: 'question', role: 'user', content: '请描述这个代谢组丰度矩阵。' },
    { id: 'answer', role: 'assistant', content: '目前只有描述性汇总，没有进行显著性检验。' },
  ] });
}

describe('modality-neutral composer actions', () => {
  it('offers input checking without loading a tutorial dataset or choosing an analysis method', () => {
    render(<InputConsole />);
    expect(screen.queryByText(/GSE52778|气道转录组|哮喘|双引擎/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '检查输入数据' }));
    const composer = screen.getByRole('textbox', { name: 'Biomni 指令输入框' });
    expect(composer).toHaveFocus();
    expect(composer).toHaveValue(useBiomniStore.getState().composerDraft);
    expect(useBiomniStore.getState().composerDraft).toContain('实际上传');
    expect(useBiomniStore.getState().composerDraft).not.toMatch(/GSE52778|CRISPLD2|DUSP1|COL1A1|PyDESeq2|edgeR/);
    expect(submit).not.toHaveBeenCalled();
  });

  it.each([
    ['核对结果', '未执行'],
    ['整理交付', '复现'],
    ['讨论下一步', '不执行'],
  ])('stages %s against the actual session without auto-submitting', (label, evidenceWord) => {
    existingConversation();
    render(<InputConsole />);
    expect(screen.queryByText(/哮喘|GO\/KEGG|qPCR|转录组配对|推荐下一步/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: label }));
    const draft = useBiomniStore.getState().composerDraft;
    expect(draft).toContain(evidenceWord);
    expect(draft).not.toMatch(/CRISPLD2|COL1A1|DUSP1|气道|地塞米松|显著失调的基因集/);
    expect(screen.getByRole('textbox')).toHaveFocus();
    expect(submit).not.toHaveBeenCalled();
  });

  it('preserves an existing draft and pending attachments when selecting an action', () => {
    existingConversation();
    const userDraft = '请保留我要求的蛋白组分组设计，不要重新计算。';
    useBiomniStore.setState({ composerDraft: userDraft, pendingMessageFiles: ['uploads/proteins.csv'] });
    render(<InputConsole />);
    fireEvent.click(screen.getByRole('button', { name: '整理交付' }));
    expect(useBiomniStore.getState().composerDraft).toMatch(new RegExp(`^${userDraft}\\n\\n`));
    expect(useBiomniStore.getState().pendingMessageFiles).toEqual(['uploads/proteins.csv']);
    expect(submit).not.toHaveBeenCalled();
  });

  it('submits a staged action only after the user explicitly presses Enter', () => {
    existingConversation();
    render(<InputConsole />);
    fireEvent.click(screen.getByRole('button', { name: '核对结果' }));
    expect(submit).not.toHaveBeenCalled();
    const draft = useBiomniStore.getState().composerDraft;
    fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Enter' });
    expect(submit).toHaveBeenCalledOnce();
    expect(submit).toHaveBeenCalledWith(draft);
  });

  it('hides editing shortcuts during execution and keeps Stop available', () => {
    existingConversation();
    useBiomniStore.setState({ isStreaming: true });
    render(<InputConsole />);
    for (const label of ['检查输入数据', '核对结果', '整理交付', '讨论下一步']) {
      expect(screen.queryByRole('button', { name: label })).not.toBeInTheDocument();
    }
    expect(screen.getByRole('button', { name: '停止当前运行' })).toBeInTheDocument();
    expect(submit).not.toHaveBeenCalled();
  });

  it.each(['zh', 'en'] as const)('localizes all four labels and staged prompts in %s mode', (locale) => {
    useBiomniStore.setState({ locale });
    render(<InputConsole />);
    fireEvent.click(screen.getByRole('button', { name: locale === 'zh' ? '检查输入数据' : 'Check input data' }));
    expect(useBiomniStore.getState().composerDraft).toContain(locale === 'zh' ? '实际上传' : 'uploaded');
    act(() => { existingConversation(); useBiomniStore.setState({ composerDraft: '' }); });
    const prompts: string[] = [];
    for (const [label, token] of locale === 'zh'
      ? [['核对结果', '标明未执行'], ['整理交付', '缺少的文件'], ['讨论下一步', '不执行新的分析']]
      : [['Review results', 'not run'], ['Organize delivery', 'missing files'], ['Discuss next steps', 'do not execute new analyses']]) {
      act(() => useBiomniStore.setState({ composerDraft: '' }));
      fireEvent.click(screen.getByRole('button', { name: label }));
      const draft = useBiomniStore.getState().composerDraft;
      expect(draft).toContain(token);
      prompts.push(draft);
      if (locale === 'zh') expect(draft).toMatch(/[\u4e00-\u9fff]/);
      else expect(draft).not.toMatch(/[\u4e00-\u9fff]/);
    }
    expect(new Set(prompts).size).toBe(3);
    expect(submit).not.toHaveBeenCalled();
  });

  it('opens the design confirmation only for a first data-analysis request with two inputs', () => {
    useBiomniStore.setState({
      composerDraft: '请比较 treated 和 control 的表达矩阵。',
      pendingMessageFiles: ['uploads/counts.csv', 'uploads/metadata.csv'],
    });
    render(<InputConsole />);

    fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Enter' });

    expect(screen.getByTestId('design-wizard-modal')).toBeInTheDocument();
    expect(submit).not.toHaveBeenCalled();
  });
});
