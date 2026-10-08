import type { GenePoint } from '../components/bio/VolcanoPlotStudio';

export function isDegTable(columns: string[]): boolean {
  if (!columns || columns.length < 2) return false;
  const lowerCols = columns.map((c) => c.toLowerCase().trim());
  const hasLogFc = lowerCols.some(
    (c) =>
      c.includes('log2foldchange') ||
      c === 'log2fc' ||
      c === 'logfc' ||
      c === 'mean_logfc' ||
      c === 'deseq2_log2fc'
  );
  const hasPval = lowerCols.some(
    (c) =>
      c === 'padj' ||
      c === 'fdr' ||
      c === 'adj.p.val' ||
      c.includes('pvalue') ||
      c.includes('padj') ||
      c === 'edger_fdr' ||
      c === 'deseq2_padj'
  );
  return hasLogFc && hasPval;
}

export function parseDegTable(columns: string[], rows: string[][]): GenePoint[] {
  if (!isDegTable(columns) || !rows || rows.length === 0) {
    return [];
  }

  const lowerCols = columns.map((c) => c.toLowerCase().trim());

  // Find gene column (default to col 0 if named gene/symbol or not found)
  let geneColIdx = lowerCols.findIndex(
    (c) => c === 'gene' || c === 'symbol' || c === 'gene_name' || c === 'id' || c === 'gene_id'
  );
  if (geneColIdx === -1) {
    geneColIdx = 0;
  }

  // Find log2fc column
  const lfcColIdx = lowerCols.findIndex(
    (c) =>
      c.includes('log2foldchange') ||
      c === 'log2fc' ||
      c === 'logfc' ||
      c === 'mean_logfc' ||
      c === 'deseq2_log2fc'
  );

  // Find padj/fdr column
  let fdrColIdx = lowerCols.findIndex(
    (c) =>
      c === 'padj' ||
      c === 'fdr' ||
      c === 'adj.p.val' ||
      c === 'deseq2_padj' ||
      c === 'mean_padj' ||
      c.includes('padj')
  );
  if (fdrColIdx === -1) {
    fdrColIdx = lowerCols.findIndex((c) => c.includes('pvalue') || c === 'p_val' || c === 'p');
  }

  if (lfcColIdx === -1 || fdrColIdx === -1) {
    return [];
  }

  const results: GenePoint[] = [];

  for (let i = 0; i < rows.length; i++) {
    const row = rows[i];
    const gene = (row[geneColIdx] ?? `Gene_${i + 1}`).trim();
    const lfcVal = parseFloat(row[lfcColIdx] ?? '');
    const fdrVal = parseFloat(row[fdrColIdx] ?? '');

    if (isNaN(lfcVal) || isNaN(fdrVal)) continue;

    const clampedFdr = Math.max(fdrVal, 1e-50);
    const negLog10 = -Math.log10(clampedFdr);
    const isSig = fdrVal < 0.05 && Math.abs(lfcVal) >= 1.0;
    const cat = isSig ? (lfcVal > 0 ? '显著上调' : '显著下调') : '无显著变化';

    results.push({
      gene,
      log2fc: Math.round(lfcVal * 1000) / 1000,
      deseq2_fdr: fdrVal,
      edger_fdr: fdrVal,
      neg_log10_fdr: Math.round(negLog10 * 100) / 100,
      is_significant: isSig,
      category: cat,
      title: `${gene}: log2FC = ${lfcVal > 0 ? '+' : ''}${lfcVal.toFixed(2)}, FDR = ${fdrVal < 1e-4 ? fdrVal.toExponential(2) : fdrVal.toFixed(4)}`,
      detail: `差异统计: p-adj=${fdrVal < 1e-4 ? fdrVal.toExponential(2) : fdrVal.toFixed(4)}, log2FoldChange=${lfcVal.toFixed(2)}`,
    });
  }

  // Automatically mark top 3 up and top 3 down as landmarks
  const sigUp = results.filter((g) => g.is_significant && g.log2fc > 0).sort((a, b) => a.deseq2_fdr - b.deseq2_fdr);
  const sigDown = results.filter((g) => g.is_significant && g.log2fc < 0).sort((a, b) => a.deseq2_fdr - b.deseq2_fdr);

  const topLandmarks = new Set([
    ...sigUp.slice(0, 3).map((g) => g.gene),
    ...sigDown.slice(0, 3).map((g) => g.gene),
  ]);

  for (const g of results) {
    if (topLandmarks.has(g.gene)) {
      g.is_landmark = true;
    }
  }

  return results;
}
