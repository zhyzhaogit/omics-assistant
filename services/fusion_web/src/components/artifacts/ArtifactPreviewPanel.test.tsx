import { describe, it, expect } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { ArtifactPreviewPanel } from './ArtifactTree';

describe('ArtifactPreviewPanel', () => {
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
      />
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
      />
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
          contentUrl: 'http://example.com/volcano.png',
        }}
        expanded
      />
    );

    const img = screen.getByRole('img');
    expect(img).toHaveAttribute('src', 'http://example.com/volcano.png');

    const zoomButton = screen.getByText('放大原图');
    fireEvent.click(zoomButton);

    // Lightbox modal contains second img
    const imgs = screen.getAllByRole('img');
    expect(imgs.length).toBe(2);
  });
});
