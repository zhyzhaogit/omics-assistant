import { describe, it, expect } from 'vitest';
import { isDegTable, parseDegTable } from './degParser';

describe('degParser', () => {
  it('detects DEG table headers correctly', () => {
    expect(isDegTable(['gene', 'baseMean', 'log2FoldChange', 'pvalue', 'padj'])).toBe(true);
    expect(isDegTable(['Gene', 'log2fc', 'fdr'])).toBe(true);
    expect(isDegTable(['Sample', 'Group', 'Batch'])).toBe(false);
    expect(isDegTable(['Gene', 'Counts'])).toBe(false);
  });

  it('parses DEG rows into GenePoints with correct sign and significance', () => {
    const columns = ['Gene', 'baseMean', 'log2FoldChange', 'lfcSE', 'stat', 'pvalue', 'padj'];
    const rows = [
      ['BRCA1', '842.17', '2.396', '0.325', '7.37', '1.68e-13', '8.41e-12'],
      ['TP53', '120.88', '-2.195', '0.333', '-6.57', '4.79e-11', '1.19e-09'],
      ['ACTB', '500.00', '0.120', '0.200', '0.60', '0.50', '0.80'],
    ];

    const genes = parseDegTable(columns, rows);
    expect(genes.length).toBe(3);

    // Check BRCA1
    const brca1 = genes.find((g) => g.gene === 'BRCA1')!;
    expect(brca1).toBeDefined();
    expect(brca1.log2fc).toBe(2.396);
    expect(brca1.deseq2_fdr).toBe(8.41e-12);
    expect(brca1.is_significant).toBe(true);
    expect(brca1.category).toBe('显著上调');
    expect(brca1.is_landmark).toBe(true);

    // Check TP53
    const tp53 = genes.find((g) => g.gene === 'TP53')!;
    expect(tp53).toBeDefined();
    expect(tp53.log2fc).toBe(-2.195);
    expect(tp53.deseq2_fdr).toBe(1.19e-09);
    expect(tp53.is_significant).toBe(true);
    expect(tp53.category).toBe('显著下调');
    expect(tp53.is_landmark).toBe(true);

    // Check ACTB
    const actb = genes.find((g) => g.gene === 'ACTB')!;
    expect(actb).toBeDefined();
    expect(actb.is_significant).toBe(false);
    expect(actb.category).toBe('无显著变化');
  });

  it('handles empty or malformed inputs gracefully', () => {
    expect(parseDegTable([], [])).toEqual([]);
    expect(parseDegTable(['A', 'B'], [['1', '2']])).toEqual([]);
  });
});
