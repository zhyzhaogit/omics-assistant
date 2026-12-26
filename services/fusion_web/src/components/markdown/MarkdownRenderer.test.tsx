import { describe, it, expect, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { MarkdownRenderer } from './MarkdownRenderer';
import { useOmicsStore } from '../../store/useOmicsStore';

describe('MarkdownRenderer', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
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
    const previewSpy = vi.fn().mockResolvedValue(true);
    useOmicsStore.setState({
      previewArtifactByName: previewSpy,
    });

    const content = '差异分析已生成 `de_results.csv` 以及火山图 `volcano.png`。';
    render(<MarkdownRenderer content={content} density="chat" />);

    const pills = screen.getAllByTestId('artifact-file-pill');
    expect(pills).toHaveLength(2);

    expect(screen.getByText('de_results.csv')).toBeInTheDocument();
    expect(screen.getByText('volcano.png')).toBeInTheDocument();

    // Click the pill
    fireEvent.click(pills[0]);
    expect(previewSpy).toHaveBeenCalledWith('de_results.csv');
  });

  it('renders bare filenames in prose as clickable pills', () => {
    const previewSpy = vi.fn().mockResolvedValue(true);
    useOmicsStore.setState({
      previewArtifactByName: previewSpy,
    });

    const content = '结果已保存至 summary_report.md 文件中。';
    render(<MarkdownRenderer content={content} density="chat" />);

    const pill = screen.getByTestId('artifact-file-pill');
    expect(pill).toBeInTheDocument();
    expect(screen.getByText('summary_report.md')).toBeInTheDocument();
  });

  it('uses a relative link target rather than its filename label', () => {
    const previewSpy = vi.fn().mockResolvedValue(true);
    useOmicsStore.setState({ previewArtifactByName: previewSpy });
    render(<MarkdownRenderer content="[summary.csv](results/metabolomics/actual.csv)" />);
    fireEvent.click(screen.getByTestId('artifact-file-pill'));
    expect(previewSpy).toHaveBeenCalledExactlyOnceWith('results/metabolomics/actual.csv');
  });

  it('preserves an exact frozen target for a generically labelled file link', () => {
    const path = `.artifacts/run-original/${'a'.repeat(64)}/results/summary.csv`;
    const previewSpy = vi.fn().mockResolvedValue(true);
    useOmicsStore.setState({ previewArtifactByName: previewSpy });
    render(<MarkdownRenderer content={`[查看结果](${path})`} />);
    fireEvent.click(screen.getByTestId('artifact-file-pill'));
    expect(previewSpy).toHaveBeenCalledExactlyOnceWith(path);
  });

  it('recognizes a relative source path in inline code without dropping directories', () => {
    const previewSpy = vi.fn().mockResolvedValue(true);
    useOmicsStore.setState({ previewArtifactByName: previewSpy });
    render(<MarkdownRenderer content="查看 `results/metabolomics/summary.csv`。" />);
    fireEvent.click(screen.getByTestId('artifact-file-pill'));
    expect(previewSpy).toHaveBeenCalledExactlyOnceWith('results/metabolomics/summary.csv');
  });

  it.each([
    'https://example.org/summary.csv',
    '//example.org/summary.csv',
    '/api/v1/sessions/other/artifacts/artifact-original/content',
    '#summary.csv',
    'mailto:help@example.org',
    '../summary.csv',
  ])('preserves %s as an ordinary link rather than opening a local namesake', (href) => {
    const previewSpy = vi.fn();
    useOmicsStore.setState({ previewArtifactByName: previewSpy });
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

  it('does not reinterpret a custom-scheme link as a local file or bypass URL sanitization', () => {
    const previewSpy = vi.fn();
    useOmicsStore.setState({ previewArtifactByName: previewSpy });
    const { container } = render(<MarkdownRenderer content="[`summary.csv`](sandbox:/results/summary.csv)" />);
    expect(container.querySelector('a')).toBeInTheDocument();
    expect(container.querySelector('a')).not.toHaveAttribute('href', 'sandbox:/results/summary.csv');
    expect(screen.queryByTestId('artifact-file-pill')).not.toBeInTheDocument();
    expect(previewSpy).not.toHaveBeenCalled();
  });

  it('uses the relative href with a formatted filename label', () => {
    const previewSpy = vi.fn().mockResolvedValue(true);
    useOmicsStore.setState({ previewArtifactByName: previewSpy });
    render(<MarkdownRenderer content="[**`summary.csv`**](results/actual.csv)" />);
    fireEvent.click(screen.getByTestId('artifact-file-pill'));
    expect(previewSpy).toHaveBeenCalledExactlyOnceWith('results/actual.csv');
  });

  it('decodes a relative URL path before locating the actual artifact', () => {
    const previewSpy = vi.fn().mockResolvedValue(true);
    useOmicsStore.setState({ previewArtifactByName: previewSpy });
    render(<MarkdownRenderer content="[summary.csv](results/%E4%BB%A3%E8%B0%A2%E7%BB%84/summary.csv)" />);
    fireEvent.click(screen.getByTestId('artifact-file-pill'));
    expect(previewSpy).toHaveBeenCalledExactlyOnceWith('results/代谢组/summary.csv');
  });

  it('explains an unresolved relative reference without opening an unrelated URL', async () => {
    const previewSpy = vi.fn().mockResolvedValue(false);
    const openSpy = vi.spyOn(window, 'open').mockImplementation(() => null);
    useOmicsStore.setState({ previewArtifactByName: previewSpy, locale: 'zh' });
    render(<MarkdownRenderer content="[summary.csv](results/summary.csv)" />);
    fireEvent.click(screen.getByTestId('artifact-file-pill'));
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
