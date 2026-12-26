import { afterEach, describe, it, expect, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { ArtifactPreviewPanel, classifyArtifactTier } from './ArtifactPreviewContent';
import { useOmicsStore } from '../../store/useOmicsStore';

afterEach(() => vi.unstubAllGlobals());

describe('ArtifactPreviewPanel', () => {
  it('does not describe ordinary table previews as generated charts', () => {
    render(
      <ArtifactPreviewPanel
        preview={{ kind: 'table', name: 'summary.csv', columns: ['metric', 'value'], rows: [['mean', '5']] }}
      />,
    );
    expect(screen.getByText('当前文件：summary.csv')).toBeInTheDocument();
    expect(screen.queryByTestId('chart-preview-source')).not.toBeInTheDocument();
  });

  const degPreview = {
    kind: 'table' as const,
    name: 'actual-results.csv',
    columns: ['gene', 'log2FoldChange', 'padj'],
    rows: [['CURRENT_GENE', '2.0', '0.01']],
  };

  it('derives charts only from current rows and labels the current source, without fetching raw expression', async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ samples: [] }) });
    vi.stubGlobal('fetch', fetchMock);
    useOmicsStore.setState({ activeSessionId: 'has-real-session' });
    render(<ArtifactPreviewPanel preview={degPreview} expanded />);
    fireEvent.click(screen.getByRole('button', { name: '交互火山图' }));
    const studio = await screen.findByTestId('volcano-studio', {}, { timeout: 5000 });
    expect(studio).toHaveTextContent('CURRENT_GENE');
    expect(fetchMock).not.toHaveBeenCalled();
    expect(screen.queryByText(/Dexamethasone vs Control/)).not.toBeInTheDocument();
    expect(screen.queryByText('双引擎共识高置信')).not.toBeInTheDocument();
    expect(screen.getByTestId('chart-preview-source')).toHaveTextContent('actual-results.csv');
    expect(screen.getByTestId('chart-preview-source')).toHaveTextContent('当前文件预览行');
    expect(screen.getByTestId('chart-preview-source')).toHaveTextContent('非重新分析或智能体原始图');
    expect(screen.queryByText(/配对轨迹/)).not.toBeInTheDocument();
  });

  it('labels enrichment preview charts with the same source boundary', () => {
    render(
      <ArtifactPreviewPanel
        preview={{
          kind: 'table',
          name: 'terms.csv',
          columns: ['term', 'padj', 'count', 'genes'],
          rows: [['Pathway X', '0.01', '2', 'A;B']],
        }}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: '富集气泡图' }));
    expect(screen.getByTestId('chart-preview-source')).toHaveTextContent('terms.csv');
    expect(screen.getByTestId('chart-preview-source')).toHaveTextContent('当前文件预览行');
  });

  it('resets chart mode when directly switching files', () => {
    const { rerender } = render(<ArtifactPreviewPanel preview={degPreview} expanded />);
    fireEvent.click(screen.getByRole('button', { name: '交互火山图' }));
    rerender(<ArtifactPreviewPanel preview={{ ...degPreview, name: 'next-results.csv' }} expanded />);
    expect(screen.getByRole('table')).toBeInTheDocument();
    expect(screen.getByPlaceholderText('搜索基因名或关键词…')).toHaveValue('');
  });

  it('resets filters and sorting when switching files', () => {
    const { rerender } = render(<ArtifactPreviewPanel preview={degPreview} expanded />);
    fireEvent.change(screen.getByPlaceholderText('搜索基因名或关键词…'), { target: { value: 'CURRENT' } });
    fireEvent.click(screen.getByText('gene'));
    rerender(
      <ArtifactPreviewPanel
        preview={{
          ...degPreview,
          name: 'next-results.csv',
          rows: [
            ['Z_NEW', '1', '0.01'],
            ['A_NEW', '2', '0.02'],
          ],
        }}
        expanded
      />,
    );
    expect(screen.getByPlaceholderText('搜索基因名或关键词…')).toHaveValue('');
    expect(screen.getAllByRole('cell')[0]).toHaveTextContent('Z_NEW');
  });

  it('unmounts charts during loading and resets same-name new versions', () => {
    const { rerender } = render(<ArtifactPreviewPanel preview={degPreview} expanded />);
    fireEvent.click(screen.getByRole('button', { name: '交互火山图' }));
    rerender(
      <ArtifactPreviewPanel preview={{ kind: 'text', name: degPreview.name, content: 'Loading preview…' }} expanded />,
    );
    expect(screen.queryByText('CURRENT_GENE')).not.toBeInTheDocument();
    rerender(<ArtifactPreviewPanel preview={{ ...degPreview, rows: [['NEW_VERSION', '3', '0.02']] }} expanded />);
    expect(screen.getByRole('table')).toBeInTheDocument();
    expect(screen.getByText('NEW_VERSION')).toBeInTheDocument();
  });

  it('does not carry a lightbox into a different image version', () => {
    const { rerender } = render(
      <ArtifactPreviewPanel preview={{ kind: 'image', name: 'same.png', contentUrl: '/v1/content' }} expanded />,
    );
    fireEvent.click(screen.getByText('放大原图'));
    expect(screen.getAllByRole('img')).toHaveLength(2);
    rerender(
      <ArtifactPreviewPanel preview={{ kind: 'image', name: 'same.png', contentUrl: '/v2/content' }} expanded />,
    );
    expect(screen.getAllByRole('img')).toHaveLength(1);
    expect(screen.getByRole('img')).toHaveAttribute('src', '/v2/content');
  });

  it('renders table preview with columns and rows, and supports filtering', () => {
    render(
      <ArtifactPreviewPanel
        preview={{
          kind: 'table',
          name: 'de_results.csv',
          columns: ['gene', 'log2FC', 'pvalue'],
          rows: [
            ['GENE01', '2.45', '0.001'],
            ['GENE02', '1.82', '0.005'],
            ['GENE07', '-1.95', '0.002'],
          ],
        }}
        expanded
      />,
    );

    expect(screen.getByText('GENE01')).toBeInTheDocument();
    expect(screen.getByText('GENE02')).toBeInTheDocument();
    expect(screen.getByText('GENE07')).toBeInTheDocument();

    const searchInput = screen.getByPlaceholderText('搜索基因名或关键词…');
    fireEvent.change(searchInput, { target: { value: 'GENE07' } });

    expect(screen.getByText('GENE07')).toBeInTheDocument();
    expect(screen.queryByText('GENE01')).not.toBeInTheDocument();
    expect(screen.queryByText('GENE02')).not.toBeInTheDocument();
    expect(screen.getByText('1 / 3 行')).toBeInTheDocument();
  });

  it('supports sorting columns on header click', () => {
    render(
      <ArtifactPreviewPanel
        preview={{
          kind: 'table',
          name: 'de_results.csv',
          columns: ['gene', 'pvalue'],
          rows: [
            ['GENE02', '0.05'],
            ['GENE01', '0.01'],
            ['GENE03', '0.02'],
          ],
        }}
        expanded
      />,
    );

    const geneHeader = screen.getByText('gene');
    fireEvent.click(geneHeader); // asc: GENE01, GENE02, GENE03

    const cells = screen.getAllByRole('cell');
    expect(cells[0]).toHaveTextContent('GENE01');
    expect(cells[2]).toHaveTextContent('GENE02');
    expect(cells[4]).toHaveTextContent('GENE03');
  });

  it('renders image preview and opens lightbox on zoom button click', () => {
    render(
      <ArtifactPreviewPanel
        preview={{
          kind: 'image',
          name: 'volcano.png',
          contentUrl: '/api/v1/sessions/s1/artifacts/immutable-v2/content',
        }}
        expanded
      />,
    );

    const img = screen.getByRole('img');
    expect(img).toHaveAttribute('src', '/api/v1/sessions/s1/artifacts/immutable-v2/content');

    const zoomButton = screen.getByText('放大原图');
    fireEvent.click(zoomButton);

    // Lightbox modal contains second img
    const imgs = screen.getAllByRole('img');
    expect(imgs.length).toBe(2);
    for (const image of imgs)
      expect(image).toHaveAttribute('src', '/api/v1/sessions/s1/artifacts/immutable-v2/content');
  });

  it('renders embedded PDF viewer with inline URL and fallback download/open links', () => {
    render(
      <ArtifactPreviewPanel
        preview={{
          kind: 'pdf',
          name: 'figure_1.pdf',
          inlineUrl: '/api/v1/sessions/s1/artifacts/a-pdf/content?inline=1',
          downloadUrl: '/api/v1/sessions/s1/artifacts/a-pdf/content',
          contentUrl: '/api/v1/sessions/s1/artifacts/a-pdf/content?inline=1',
        }}
        expanded
      />,
    );

    const iframe = screen.getByTestId('pdf-preview-frame');
    expect(iframe).toHaveAttribute('src', '/api/v1/sessions/s1/artifacts/a-pdf/content?inline=1');
    expect(screen.getByTestId('pdf-open-new-tab')).toHaveAttribute(
      'href',
      '/api/v1/sessions/s1/artifacts/a-pdf/content?inline=1',
    );
    expect(screen.getByTestId('pdf-fallback-download')).toHaveAttribute(
      'href',
      '/api/v1/sessions/s1/artifacts/a-pdf/content',
    );
    expect(screen.getByTestId('pdf-fallback-download')).toHaveAttribute('download');
  });

  it('renders HTML report in strict sandbox="allow-scripts" iframe without allow-same-origin and toggles to source view', () => {
    const htmlDoc = '<!doctype html><html><body><div id="plotly">Interactive Chart</div></body></html>';
    render(
      <ArtifactPreviewPanel
        preview={{
          kind: 'html',
          name: 'plotly_report.html',
          content: htmlDoc,
          contentUrl: '/api/v1/sessions/s1/artifacts/a-html/content',
        }}
        expanded
      />,
    );

    const iframe = screen.getByTestId('html-preview-iframe');
    expect(iframe).toHaveAttribute('sandbox', 'allow-scripts');
    expect(iframe.getAttribute('sandbox')).not.toContain('allow-same-origin');
    expect(iframe).toHaveAttribute('referrerpolicy', 'no-referrer');
    expect(iframe.getAttribute('srcdoc')).toContain('Content-Security-Policy');
    expect(iframe.getAttribute('srcdoc')).toContain('<div id="plotly">Interactive Chart</div>');

    // Toggle to source code view
    fireEvent.click(screen.getByTestId('html-toggle-source'));
    expect(screen.queryByTestId('html-preview-iframe')).not.toBeInTheDocument();
    expect(screen.getByTestId('code-artifact-preview')).toBeInTheDocument();
    expect(screen.getByTestId('code-artifact-preview').textContent).toContain('Interactive Chart');
    expect(screen.getAllByTestId('code-line-number').length).toBeGreaterThanOrEqual(1);

    // Toggle back to interactive preview
    fireEvent.click(screen.getByTestId('html-toggle-preview'));
    const restoredIframe = screen.getByTestId('html-preview-iframe');
    expect(restoredIframe).toHaveAttribute('sandbox', 'allow-scripts');
    expect(restoredIframe.getAttribute('sandbox')).not.toContain('allow-same-origin');
  });

  it('renders syntax-highlighted code with line numbers for python and R artifacts', () => {
    render(
      <ArtifactPreviewPanel
        preview={{
          kind: 'code',
          name: 'deseq2_run.py',
          language: 'python',
          content: 'import numpy as np\ndef calc(x):\n    return x * 2',
        }}
        expanded
      />,
    );

    const preview = screen.getByTestId('code-artifact-preview');
    expect(screen.getByTestId('code-preview-language')).toHaveTextContent('PYTHON');
    expect(screen.getAllByTestId('code-line-number').map((el) => el.textContent)).toEqual(['1', '2', '3']);
    expect(preview.querySelector('.hljs-keyword')).not.toBeNull();
  });

  it('renders read-only notebook preview for .ipynb artifacts', async () => {
    render(
      <ArtifactPreviewPanel
        preview={{
          kind: 'notebook',
          name: 'analysis.ipynb',
          language: 'python',
          totalCells: 2,
          cells: [
            { cellType: 'markdown', source: '## QC Summary' },
            {
              cellType: 'code',
              executionCount: 1,
              source: 'print("hello")',
              outputs: [{ outputType: 'stream', streamName: 'stdout', text: 'hello\n' }],
            },
          ],
        }}
        expanded
      />,
    );

    expect(await screen.findByTestId('notebook-preview', {}, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.getByText('QC Summary')).toBeInTheDocument();
    expect(screen.getByTestId('notebook-exec-count')).toHaveTextContent('In [1]:');
    expect(screen.getByTestId('notebook-output-text')).toHaveTextContent('hello');
  });

  it('classifies deliverables vs intermediates reliably', () => {
    expect(classifyArtifactTier({ filename: 'volcano.png', path: 'results/volcano.png' })).toBe('deliverable');
    expect(
      classifyArtifactTier({
        filename: 'de_genes.csv',
        path: `.artifacts/run-1/${'d'.repeat(64)}/results/de_genes.csv`,
      }),
    ).toBe('deliverable');
    expect(classifyArtifactTier({ filename: 'deseq2.log', path: 'logs/deseq2.log' })).toBe('intermediate');
    expect(classifyArtifactTier({ filename: 'tmp_counts.csv', path: 'tmp/tmp_counts.csv' })).toBe('intermediate');
  });

  it('keeps plot labels and cutoff decisions aligned with unrounded source values', async () => {
    render(
      <ArtifactPreviewPanel
        preview={{
          kind: 'table',
          name: 'r_de_results.csv',
          columns: ['gene', 'log2FoldChange_r', 'padj_r'],
          rows: [
            ['NEAR', '0.99999', '0.049999'],
            ['ZERO', '0', '0.001'],
            ['LIMIT', '2', '0.05'],
          ],
        }}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: '交互火山图' }));
    const studio = await screen.findByTestId('volcano-studio');
    expect(studio).toHaveTextContent('−log₁₀ (padj_r)');
    expect(studio).toHaveTextContent('未达当前阈值');
    expect(studio).not.toHaveTextContent(/引物|DESeq2|edgeR/);
    expect(studio.querySelectorAll('svg text')).not.toHaveLength(0);
    fireEvent.change(screen.getByRole('slider', { name: '|log2FoldChange_r|' }), { target: { value: '0' } });
    expect(studio).toHaveTextContent('该基因达到当前图中阈值');
    expect(screen.getAllByText('NEAR')).toHaveLength(2);
    expect(screen.queryByText('ZERO')).toBeNull();
    expect(screen.queryByText('LIMIT')).toBeNull();
  });

  it('keeps a clear partial-preview warning in volcano mode', () => {
    render(
      <ArtifactPreviewPanel
        preview={{
          kind: 'table',
          name: 'de.csv',
          columns: ['gene', 'log2FoldChange', 'padj'],
          rows: [['GENE1', '2.0', '0.01']],
          truncated: true,
        }}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: '交互火山图' }));
    expect(screen.getByTestId('chart-preview-truncated-warning')).toHaveTextContent('仅基于当前预览');
    expect(screen.getByTestId('chart-preview-truncated-warning')).toHaveTextContent('不能代表完整结果');
  });
});
