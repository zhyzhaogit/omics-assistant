import { describe, it, expect, vi, beforeEach } from 'vitest';
import { downloadSvgElement, downloadCsvString } from './exportUtils';

describe('exportUtils', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('downloads CSV string as a file blob', () => {
    const createElementSpy = vi.spyOn(document, 'createElement');
    downloadCsvString('col1,col2\nval1,val2', 'test_data.csv');

    expect(createElementSpy).toHaveBeenCalledWith('a');
  });

  it('downloads SVG element as a standalone SVG file', () => {
    const createElementSpy = vi.spyOn(document, 'createElement');
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('width', '100');
    svg.setAttribute('height', '100');

    downloadSvgElement(svg as any, 'volcano_plot.svg');

    expect(createElementSpy).toHaveBeenCalledWith('a');
  });
});
