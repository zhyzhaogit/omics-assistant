import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { NotebookPreview } from './NotebookPreview';

describe('NotebookPreview', () => {
  it('renders markdown cells, syntax-highlighted code cells with execution counts, and text/error/image/svg outputs', () => {
    const rawNotebook = JSON.stringify({
      nbformat: 4,
      metadata: { kernelspec: { language: 'python' } },
      cells: [
        {
          cell_type: 'markdown',
          source: ['# Differential Expression QC\n', 'Summary of DESeq2 run.'],
        },
        {
          cell_type: 'code',
          execution_count: 3,
          source: ['import pandas as pd\n', 'df = pd.read_csv("counts.csv")\n', 'print(df.shape)'],
          outputs: [
            {
              output_type: 'stream',
              name: 'stdout',
              text: ['(2000, 6)\n'],
            },
            {
              output_type: 'display_data',
              data: {
                'image/png': 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=',
              },
            },
            {
              output_type: 'display_data',
              data: {
                'image/svg+xml': '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"></svg>',
              },
            },
          ],
        },
        {
          cell_type: 'code',
          execution_count: 4,
          source: '1 / 0',
          outputs: [
            {
              output_type: 'error',
              ename: 'ZeroDivisionError',
              evalue: 'division by zero',
              traceback: ['\u001b[0;31mZeroDivisionError\u001b[0m: division by zero'],
            },
          ],
        },
      ],
    });

    render(<NotebookPreview name="analysis.ipynb" content={rawNotebook} expanded />);

    expect(screen.getByTestId('notebook-preview')).toBeInTheDocument();
    expect(screen.getByText('Differential Expression QC')).toBeInTheDocument();
    expect(screen.getAllByTestId('notebook-code-cell')).toHaveLength(2);
    expect(screen.getAllByTestId('notebook-exec-count')[0]).toHaveTextContent('In [3]:');
    expect(screen.getAllByTestId('notebook-exec-count')[1]).toHaveTextContent('In [4]:');

    // Line numbers & syntax highlighting
    const lineNumbers = screen.getAllByTestId('code-line-number');
    expect(lineNumbers.length).toBeGreaterThanOrEqual(4);
    expect(document.querySelector('.hljs-keyword')).not.toBeNull();

    // Outputs: stream, png image, svg image (safely encoded via img data URL), error with stripped ANSI
    expect(screen.getByTestId('notebook-output-text')).toHaveTextContent('(2000, 6)');
    expect(screen.getByTestId('notebook-output-image')).toHaveAttribute(
      'src',
      expect.stringContaining('data:image/png;base64,'),
    );
    expect(screen.getByTestId('notebook-output-svg')).toHaveAttribute(
      'src',
      expect.stringContaining('data:image/svg+xml;charset=utf-8,'),
    );
    expect(screen.getByTestId('notebook-output-error')).toHaveTextContent('ZeroDivisionError: division by zero');
    expect(screen.getByTestId('notebook-output-error').textContent).not.toContain('\u001b[');
  });

  it('sandboxes HTML cell output strictly with allow-scripts and without allow-same-origin', () => {
    render(
      <NotebookPreview
        name="plot.ipynb"
        cells={[
          {
            cellType: 'code',
            source: 'fig.show()',
            executionCount: 1,
            outputs: [
              {
                outputType: 'display_data',
                html: '<div>Plotly chart</div>',
              },
            ],
          },
        ]}
        expanded
      />,
    );

    const iframe = screen.getByTestId('notebook-output-html');
    expect(iframe).toHaveAttribute('sandbox', 'allow-scripts');
    expect(iframe.getAttribute('sandbox')).not.toContain('allow-same-origin');
    expect(iframe).toHaveAttribute('referrerpolicy', 'no-referrer');
    expect(iframe.getAttribute('srcdoc')).toContain('Content-Security-Policy');
    expect(iframe.getAttribute('srcdoc')).toContain('<div>Plotly chart</div>');
  });

  it('falls back cleanly when notebook JSON is truncated or malformed', () => {
    render(<NotebookPreview name="broken.ipynb" content='{"cells": [{"cell_type": "code"' truncated />);
    expect(screen.getByTestId('notebook-preview-fallback')).toBeInTheDocument();
  });
});
