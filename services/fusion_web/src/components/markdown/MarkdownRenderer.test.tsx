import { describe, it, expect, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { fusionClient } from '../../api/fusionClient';
import { useUiStore } from '../../store/uiStore';
import { MarkdownRenderer } from './MarkdownRenderer';
import { useOmicsStore } from '../../store/useOmicsStore';

function artifact(path: string, id = path) {
  return { id, path, filename: path.split('/').pop()!, size: '1 B', type: 'data' as const, generatedAt: 'now' };
}

function mockPreview(...paths: string[]) {
  useOmicsStore.setState({ activeSessionId: 'session-a', artifacts: paths.map((path) => artifact(path)) });
  return vi.spyOn(fusionClient, 'previewArtifact').mockResolvedValue({ kind: 'text', content: 'selected' });
}

describe('MarkdownRenderer', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    useOmicsStore.setState({ artifacts: [], cloudFiles: [], runs: [], isStreaming: false, locale: 'zh' });
    useUiStore.getState().clearDockedTabs();
  });

  it('renders only HTTPS citations in static guides and never embeds remote resources or opens artifacts', () => {
    const content = [
      '[Source](https://example.org/paper)',
      '[Relative](references/table.md) [local](/results/x.csv) [network](//example.org/a)',
      '[unsafe](javascript:alert%281%29) [http](http://example.org) [credentials](https://name@example.org)',
      '![tracking](https://example.org/tracker.png) <img src="https://example.org/pixel">',
      '`summary.csv` and [`other.csv`](other.csv)',
    ].join('\n\n');
    const { container } = render(<MarkdownRenderer content={content} staticGuide density="preview" />);
    const link = screen.getByRole('link');
    expect(link.getAttribute('href')).toBe('https://example.org/paper');
    expect(link.getAttribute('rel')).toContain('noreferrer');
    expect(link.getAttribute('rel')).toContain('noopener');
    expect(container.querySelector('img, [src], iframe, button')).toBeNull();
    expect(screen.queryByTestId('artifact-file-pill')).toBeNull();
    expect(container.textContent).toContain('Relative');
    expect(container.textContent).toContain('other.csv');
  });

  it('renders multiline code blocks collapsed by default in chat density', () => {
    const markdown = `
Here is the code:
\`\`\`python
import pandas as pd
import numpy as np
df = pd.DataFrame({'a': [1, 2, 3]})
print(df)
\`\`\`
`;
    render(<MarkdownRenderer content={markdown} density="chat" />);

    // Collapsible container is present
    const collapsible = screen.getByTestId('collapsible-code-block');
    expect(collapsible).toBeInTheDocument();
    expect(screen.getByText('PYTHON')).toBeInTheDocument();
    expect(screen.getByText(/4 lines/i)).toBeInTheDocument();

    // In collapsed state, code text inside pre is not yet rendered
    expect(screen.queryByText(/import pandas as pd/)).not.toBeInTheDocument();

    // Click to expand
    fireEvent.click(collapsible.querySelector('[role="button"]')!);
    expect(screen.getByText(/import pandas as pd/)).toBeInTheDocument();

    // Click again to collapse
    fireEvent.click(collapsible.querySelector('[role="button"]')!);
    expect(screen.queryByText(/import pandas as pd/)).not.toBeInTheDocument();
  });

  it('converts <execute> tags to collapsible code blocks', () => {
    const raw = `
Before execution
<execute>
#!R
library(DESeq2)
res <- results(dds)
</execute>
After execution
`;
    render(<MarkdownRenderer content={raw} density="chat" />);

    expect(screen.getByTestId('collapsible-code-block')).toBeInTheDocument();
    expect(screen.getByText('R')).toBeInTheDocument();
    expect(screen.getByText('Before execution')).toBeInTheDocument();
    expect(screen.getByText('After execution')).toBeInTheDocument();
  });

  it('renders artifact filenames as blue clickable pills and triggers preview on click', () => {
    const previewSpy = mockPreview('de_results.csv', 'volcano.png');

    const content = '差异分析已生成 `de_results.csv` 以及火山图 `volcano.png`。';
    render(<MarkdownRenderer content={content} density="chat" />);

    const pills = screen.getAllByTestId('artifact-file-pill');
    expect(pills).toHaveLength(2);

    expect(screen.getByText('de_results.csv')).toBeInTheDocument();
    expect(screen.getByText('volcano.png')).toBeInTheDocument();

    // Click the pill
    fireEvent.click(pills[0]);
    expect(previewSpy).toHaveBeenCalledWith('session-a', 'de_results.csv');
  });

  it('opens each retry reply’s own inventory and never reopens a tab after switching sessions', async () => {
    let finish!: (value: { kind: string; content: string }) => void;
    const slow = new Promise<{ kind: string; content: string }>((resolve) => {
      finish = resolve;
    });
    const preview = mockPreview().mockReturnValueOnce(slow);
    const original = artifact(`.artifacts/run-a/${'a'.repeat(64)}/results/inventory.csv`, 'original');
    const retry = artifact(`.artifacts/run-b/${'b'.repeat(64)}/results/inventory.csv`, 'retry');
    useOmicsStore.setState({ artifacts: [original, retry] });
    render(
      <>
        <MarkdownRenderer content="查看 `inventory.csv`" runId="run-a" />
        <MarkdownRenderer content="[清单](./results/inventory.csv)" runId="run-b" />
      </>,
    );
    const [first, second] = screen.getAllByTestId('artifact-file-pill');
    fireEvent.click(first);
    expect(preview).toHaveBeenNthCalledWith(1, 'session-a', 'original');
    expect(useUiStore.getState().activeDockedTabId).toBe('artifact:original');
    fireEvent.click(second);
    expect(preview).toHaveBeenNthCalledWith(2, 'session-a', 'retry');
    expect(useUiStore.getState().activeDockedTabId).toBe('artifact:retry');
    expect(useUiStore.getState().dockedTabs[1]).toMatchObject({ sessionId: 'session-a', path: retry.path });

    useUiStore.getState().clearDockedTabs();
    useOmicsStore.setState({ activeSessionId: 'session-b', artifacts: [original], artifactPreview: { kind: 'empty' } });
    finish({ kind: 'text', content: 'late' });
    await slow;
    expect(useUiStore.getState().dockedTabs).toEqual([]);
    expect(useOmicsStore.getState().artifactPreview.kind).toBe('empty');
  });

  it('rejects an inventory belonging only to a different run', () => {
    const preview = mockPreview(`.artifacts/run-a/${'a'.repeat(64)}/inventory.csv`);
    render(<MarkdownRenderer content="`inventory.csv`" runId="run-b" />);
    expect(screen.queryByRole('button')).toBeNull();
    expect(screen.getByText('inventory.csv')).toBeVisible();
    expect(preview).not.toHaveBeenCalled();
    expect(useUiStore.getState().dockedTabs).toEqual([]);
  });

  it('keeps the missing input reply readable without a preview action', () => {
    const content = '文件缺失，请上传 absent.csv';
    const { container } = render(<MarkdownRenderer content={content} density="chat" runId="current" />);
    expect(container.textContent).toBe(content);
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('does not borrow the previous snapshot while the new reply has no run ID', () => {
    mockPreview(`.artifacts/old/${'a'.repeat(64)}/result.csv`);
    useOmicsStore.setState({ runs: [{ id: 'old', status: 'completed' }], isStreaming: true });
    render(<MarkdownRenderer content="result.csv" density="chat" />);
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('explains ambiguous names and opens only the exact current path', () => {
    const root = `.artifacts/current/${'b'.repeat(64)}`;
    const preview = mockPreview(`${root}/one/table.csv`, `${root}/two/table.csv`);
    render(<MarkdownRenderer content="查看 `table.csv` 或 [结果](./two/table.csv)" runId="current" />);
    expect(screen.getByRole('status')).toHaveTextContent('无法唯一定位');
    fireEvent.click(screen.getByRole('button'));
    expect(preview).toHaveBeenCalledExactlyOnceWith('session-a', `${root}/two/table.csv`);
  });

  it('retains unresolved file interactions outside chat', () => {
    render(<MarkdownRenderer content="`unknown.csv`" density="preview" />);
    expect(screen.getByTestId('artifact-file-pill')).toBeVisible();
  });

  it('renders bare filenames in prose as clickable pills', () => {
    mockPreview('summary_report.md');
    const content = '结果已保存至 summary_report.md 文件中。';
    render(<MarkdownRenderer content={content} density="chat" />);

    const pill = screen.getByTestId('artifact-file-pill');
    expect(pill).toBeInTheDocument();
    expect(screen.getByText('summary_report.md')).toBeInTheDocument();
  });

  it('uses a relative link target rather than its filename label', () => {
    const previewSpy = mockPreview('results/metabolomics/actual.csv');
    render(<MarkdownRenderer content="[summary.csv](results/metabolomics/actual.csv)" />);
    fireEvent.click(screen.getByTestId('artifact-file-pill'));
    expect(previewSpy).toHaveBeenCalledExactlyOnceWith('session-a', 'results/metabolomics/actual.csv');
  });

  it('preserves an exact frozen target for a generically labelled file link', () => {
    const path = `.artifacts/run-original/${'a'.repeat(64)}/results/summary.csv`;
    const previewSpy = mockPreview(path);
    render(<MarkdownRenderer content={`[查看结果](${path})`} />);
    fireEvent.click(screen.getByTestId('artifact-file-pill'));
    expect(previewSpy).toHaveBeenCalledExactlyOnceWith('session-a', path);
  });

  it('recognizes a relative source path in inline code without dropping directories', () => {
    const previewSpy = mockPreview('results/metabolomics/summary.csv');
    render(<MarkdownRenderer content="查看 `results/metabolomics/summary.csv`。" />);
    fireEvent.click(screen.getByTestId('artifact-file-pill'));
    expect(previewSpy).toHaveBeenCalledExactlyOnceWith('session-a', 'results/metabolomics/summary.csv');
  });

  it.each([
    'https://example.org/summary.csv',
    '//example.org/summary.csv',
    '/api/v1/sessions/other/artifacts/artifact-original/content',
    '#summary.csv',
    'mailto:help@example.org',
    '../summary.csv',
  ])('preserves %s as an ordinary link rather than opening a local namesake', (href) => {
    const previewSpy = mockPreview('summary.csv');
    render(<MarkdownRenderer content={`[summary.csv](${href})`} />);
    expect(screen.getByRole('link', { name: 'summary.csv' })).toHaveAttribute('href', href);
    expect(screen.queryByTestId('artifact-file-pill')).not.toBeInTheDocument();
    expect(previewSpy).not.toHaveBeenCalled();
  });

  it('does not turn an inline-code external link label into a nested file button', () => {
    render(<MarkdownRenderer content="[`summary.csv`](https://example.org/summary.csv)" />);
    expect(screen.getByRole('link', { name: 'summary.csv' })).toHaveAttribute(
      'href',
      'https://example.org/summary.csv',
    );
    expect(screen.queryByTestId('artifact-file-pill')).not.toBeInTheDocument();
  });

  it('opens sandbox CSV and PNG links using only the reply’s archived artifacts', () => {
    const root = `.artifacts/current/${'a'.repeat(64)}`;
    const preview = mockPreview(
      `.artifacts/old/${'b'.repeat(64)}/sample_totals.csv`,
      `${root}/results/sample_totals.csv`,
      `${root}/plot.png`,
    );
    useOmicsStore.setState({ loadedSessionId: 'session-a' });
    const content = '[CSV](sandbox:/mnt/data/sample_totals.csv) [PNG](sandbox:/mnt/data/plot.png)';
    const { container } = render(<MarkdownRenderer content={content} runId="current" />);
    expect(container.querySelector('a[href]')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /sample_totals.csv/ }));
    fireEvent.click(screen.getByRole('button', { name: /plot.png/ }));
    expect(preview.mock.calls).toEqual([
      ['session-a', `${root}/results/sample_totals.csv`],
      ['session-a', `${root}/plot.png`],
    ]);
  });

  it('resolves absolute workspace links only inside the active project and session', () => {
    const path = `.artifacts/current/${'b'.repeat(64)}/totals.csv`;
    const preview = mockPreview(path);
    useOmicsStore.setState({ loadedSessionId: 'session-a', activeProjectId: 'project-a' });
    const url = 'sandbox:/app/workspace/users/user-123/projects/project-a/sessions/session-a/totals.csv';
    const content = [
      url,
      url.replace('project-a', 'project-b'),
      url.replace('session-a', 'session-b'),
      url.replace('totals', '../totals'),
    ]
      .map((href) => `[download](${href})`)
      .join(' ');
    const { container } = render(<MarkdownRenderer content={content} runId="current" />);
    expect(container.querySelector('a[href]')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /totals.csv/ }));
    expect(preview.mock.calls).toEqual([['session-a', path]]);
  });

  it('keeps unbound, ambiguous, unsafe and out-of-session sandbox links inert', () => {
    const root = `.artifacts/current/${'a'.repeat(64)}`;
    mockPreview(
      `${root}/plot.png`,
      `${root}/a/x.csv`,
      `${root}/b/x.csv`,
      `.artifacts/old/${'b'.repeat(64)}/old.csv`,
      'missing.csv',
    );
    useOmicsStore.setState({ loadedSessionId: 'session-a' });
    const content = [
      'sandbox:/mnt/data/missing.csv',
      'sandbox:/mnt/data/old.csv',
      'sandbox:/mnt/data/x.csv',
      'sandbox:/mnt/data/../plot.png',
      'sandbox:/mnt/data/%2e%2e%2fplot.png',
      'sandbox:/mnt/data//plot.png',
      'sandbox:/mnt/data/plot.png?x',
      'javascript:/mnt/data/plot.png',
    ]
      .map((url) => `[plot.png](${url})`)
      .join(' ');
    const valid = '[PNG](sandbox:/mnt/data/plot.png)';
    const { container, rerender } = render(<MarkdownRenderer content={content} runId="current" />);
    expect(container.querySelector('a[href], button')).toBeNull();
    rerender(<MarkdownRenderer content={valid} />);
    expect(container.querySelector('a[href], button')).toBeNull();
    useOmicsStore.setState({ loadedSessionId: 'session-b' });
    rerender(<MarkdownRenderer content={valid} runId="current" />);
    expect(container.querySelector('a[href], button')).toBeNull();
  });

  it('does not reinterpret a custom-scheme link as a local file or bypass URL sanitization', () => {
    const previewSpy = mockPreview('summary.csv');
    const { container } = render(<MarkdownRenderer content="[`summary.csv`](sandbox:/results/summary.csv)" />);
    expect(container.querySelector('a[href]')).toBeNull();
    expect(screen.getByText('summary.csv')).toBeVisible();
    expect(screen.queryByTestId('artifact-file-pill')).not.toBeInTheDocument();
    expect(previewSpy).not.toHaveBeenCalled();
  });

  it('uses the relative href with a formatted filename label', () => {
    const previewSpy = mockPreview('results/actual.csv');
    render(<MarkdownRenderer content="[**`summary.csv`**](results/actual.csv)" />);
    fireEvent.click(screen.getByTestId('artifact-file-pill'));
    expect(previewSpy).toHaveBeenCalledExactlyOnceWith('session-a', 'results/actual.csv');
  });

  it('decodes a relative URL path before locating the actual artifact', () => {
    const previewSpy = mockPreview('results/代谢组/summary.csv');
    render(<MarkdownRenderer content="[summary.csv](results/%E4%BB%A3%E8%B0%A2%E7%BB%84/summary.csv)" />);
    fireEvent.click(screen.getByTestId('artifact-file-pill'));
    expect(previewSpy).toHaveBeenCalledExactlyOnceWith('session-a', 'results/代谢组/summary.csv');
  });

  it('explains an unresolved relative reference without opening an unrelated URL', async () => {
    mockPreview('other/summary.csv');
    const openSpy = vi.spyOn(window, 'open').mockImplementation(() => null);
    useOmicsStore.setState({ locale: 'zh' });
    render(<MarkdownRenderer content="[summary.csv](results/summary.csv)" />);
    expect(screen.queryByRole('button')).toBeNull();
    expect(await screen.findByRole('status')).toHaveTextContent('无法唯一定位');
    expect(openSpy).not.toHaveBeenCalled();
  });

  it('allows copying code from collapsible code block', async () => {
    const writeTextSpy = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, {
      clipboard: {
        writeText: writeTextSpy,
      },
    });

    const markdown = `
\`\`\`bash
echo "Testing Omics Assistant"
ls -la
\`\`\`
`;
    render(<MarkdownRenderer content={markdown} density="chat" />);

    const copyBtn = screen.getByTestId('copy-code-button');
    fireEvent.click(copyBtn);

    expect(writeTextSpy).toHaveBeenCalledWith('echo "Testing Omics Assistant"\nls -la');
    expect(await screen.findByText('已复制')).toBeInTheDocument();
  });

  it('renders LaTeX display math and bracket notation as KaTeX equations', () => {
    const markdown = `
矩阵转置结果如下：

\\[
\\text{样本} \\times \\text{基因} = 6 \\times 50
\\]

或省略斜杠的标准模型输出：

[ \\text{样本} \\times \\text{基因} = 6 \\times 50 ]
`;
    const { container } = render(<MarkdownRenderer content={markdown} density="chat" />);

    // Expect KaTeX elements to be rendered
    const katexEls = container.querySelectorAll('.katex');
    expect(katexEls.length).toBeGreaterThanOrEqual(2);
    // Expect rendered Chinese text inside KaTeX
    expect(container.textContent).toContain('样本');
    expect(container.textContent).toContain('基因');
  });

  it('renders inline LaTeX math expressions', () => {
    const markdown = '差异表达基因的筛选阈值为 \\( \\text{padj} < 0.05 \\) 且 \\( |\\log_2\\text{FC}| \\ge 1 \\)。';
    const { container } = render(<MarkdownRenderer content={markdown} density="chat" />);

    const katexEls = container.querySelectorAll('.katex');
    expect(katexEls.length).toBe(2);
  });

  it('converts unclosed or truncated <observation> tags to collapsible details block without leaking raw XML', () => {
    const raw =
      '模型输出结果：\n<observation>The output is too long to be added to context. Truncated output: gene log2fc padj';
    const { container } = render(<MarkdownRenderer content={raw} density="chat" />);

    expect(screen.getByTestId('collapsible-code-block')).toBeInTheDocument();
    expect(screen.getByText('执行观测数据 (Observation)')).toBeInTheDocument();
    expect(screen.getByText('OBSERVATION')).toBeInTheDocument();
    expect(container.textContent).not.toContain('<observation>');
  });

  it('converts unclosed <think> tags to collapsible details block without leaking raw XML', () => {
    const raw = '思考中：\n<think>正在比对 NCBI RefSeq 序列与引物 Tm 值';
    const { container } = render(<MarkdownRenderer content={raw} density="chat" />);

    expect(screen.getByTestId('collapsible-code-block')).toBeInTheDocument();
    expect(screen.getByText('思考过程')).toBeInTheDocument();
    expect(screen.getByText('THINKING')).toBeInTheDocument();
    expect(container.textContent).not.toContain('<think>');
  });

  it('renders short plain-text formula blocks directly inline instead of collapsing them as code', () => {
    const md = '合理的设计应为：\n```text\n~ cell_line + treatment\n```';
    render(<MarkdownRenderer content={md} density="chat" />);

    expect(screen.getByTestId('inline-text-block')).toHaveTextContent('~ cell_line + treatment');
    expect(screen.queryByTestId('collapsible-code-block')).not.toBeInTheDocument();
  });

  it('renders .py script deliverables as clickable ArtifactFilePill only when present in session artifacts', () => {
    useOmicsStore.setState({
      artifacts: [
        {
          id: 'art-py',
          filename: 'analyze_luad_driver_mutations.py',
          path: 'results/luad_driver_mutations/analyze_luad_driver_mutations.py',
          size: '4 KB',
          type: 'data',
          generatedAt: '00:24',
        },
      ],
      cloudFiles: [],
    });

    render(
      <MarkdownRenderer
        content={'已保存 `analyze_luad_driver_mutations.py`，不会修改 `other_helper.py`。'}
        density="chat"
      />,
    );

    const pills = screen.getAllByTestId('artifact-file-pill');
    expect(pills).toHaveLength(1);
    expect(pills[0]).toHaveTextContent('analyze_luad_driver_mutations.py');
    expect(screen.getByText('other_helper.py').tagName).toBe('CODE');
  });
});
