import { describe, it, expect } from 'vitest';
import { isDegTable, parseDegTable } from './degParser';

describe('degParser', () => {
  it('detects DEG table headers correctly', () => {
    expect(isDegTable(['gene', 'baseMean', 'log2FoldChange', 'pvalue', 'padj'])).toBe(true);
    expect(isDegTable(['Gene', 'log2fc', 'fdr'])).toBe(true);
    expect(isDegTable(['Sample', 'Group', 'Batch'])).toBe(false);
    expect(isDegTable(['Gene', 'Counts'])).toBe(false);
  });

  it('parses DEG rows into GenePoints with the reported effect and adjusted statistic', () => {
    const columns = ['Gene', 'baseMean', 'log2FoldChange', 'lfcSE', 'stat', 'pvalue', 'padj'];
    const rows = [
      ['BRCA1', '842.17', '2.396', '0.325', '7.37', '1.68e-13', '8.41e-12'],
      ['TP53', '120.88', '-2.195', '0.333', '-6.57', '4.79e-11', '1.19e-09'],
      ['ACTB', '500.00', '0.120', '0.200', '0.60', '0.50', '0.80'],
    ];

    const genes = parseDegTable(columns, rows);
    expect(genes.length).toBe(3);

    expect(genes[0]).toMatchObject({ gene: 'BRCA1', effect: 2.396, adjustedP: 8.41e-12, adjustedPLabel: 'padj' });
    expect(genes[1]).toMatchObject({ gene: 'TP53', effect: -2.195, adjustedP: 1.19e-9 });
    expect(genes[2]).toMatchObject({ gene: 'ACTB', effect: 0.12, adjustedP: 0.8 });
  });

  it('uses paired R columns and preserves exact values near cutoffs', () => {
    const genes = parseDegTable(['gene', 'log2FoldChange_r', 'padj_r'], [['A', '0.99999', '0.049999']]);
    expect(genes[0]).toMatchObject({
      gene: 'A',
      effect: 0.99999,
      adjustedP: 0.049999,
      effectLabel: 'log2FoldChange_r',
      adjustedPLabel: 'padj_r',
    });
    expect(isDegTable(['gene', 'log2FoldChange_r', 'padj'])).toBe(false);
    expect(isDegTable(['gene', 'log2fc', 'padj_threshold'])).toBe(false);
  });

  it('skips incomplete records and does not invent identifiers or coerce blanks to zero', () => {
    const genes = parseDegTable(
      ['gene', 'log2fc', 'fdr'],
      [
        ['', '2', '0.1'],
        ['A', '', '0.1'],
        ['B', '2', '0.1foo'],
        ['C', '2', ''],
        ['D', '0', '0'],
      ],
    );
    expect(genes).toHaveLength(1);
    expect(genes[0]).toMatchObject({ gene: 'D', effect: 0, adjustedP: 0 });
  });

  it('handles empty or malformed inputs gracefully', () => {
    expect(parseDegTable([], [])).toEqual([]);
    expect(parseDegTable(['A', 'B'], [['1', '2']])).toEqual([]);
  });

  it('does not promote raw p-values to FDR values', () => {
    const columns = ['Gene', 'log2FoldChange', 'pvalue'];
    expect(isDegTable(columns)).toBe(false);
    expect(parseDegTable(columns, [['BRCA1', '2.1', '0.001']])).toEqual([]);
  });

  it('rejects non-finite and out-of-range statistics', () => {
    const columns = ['Gene', 'log2FoldChange', 'padj'];
    const genes = parseDegTable(columns, [
      ['VALID', '1.5', '0.01'],
      ['NAN', 'NaN', '0.01'],
      ['INF', 'Infinity', '0.01'],
      ['NEGATIVE', '1.5', '-0.1'],
      ['TOO_HIGH', '1.5', '1.1'],
      ['INF_FDR', '1.5', 'Infinity'],
    ]);
    expect(genes.map((gene) => gene.gene)).toEqual(['VALID']);
  });
});
