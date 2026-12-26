export interface GenePoint {
  gene: string;
  effect: number;
  adjustedP: number;
  negLog10AdjustedP: number;
  effectLabel: string;
  adjustedPLabel: string;
}

// Keep paired statistics together when a table contains more than one analysis.
const statisticPairs = [
  [
    ['log2foldchange', 'log2fc', 'logfc'],
    ['padj', 'fdr', 'adj.p.val'],
  ],
  [['log2foldchange_r'], ['padj_r']],
  [['mean_logfc'], ['mean_padj', 'padj', 'fdr']],
  [
    ['deseq2_log2fc', 'deseq2_log2foldchange'],
    ['deseq2_padj', 'deseq2_fdr'],
  ],
  [['edger_logfc', 'edger_log2fc'], ['edger_fdr']],
  [
    ['log2foldchange', 'log2fc', 'logfc'],
    ['edger_fdr', 'deseq2_padj', 'mean_padj'],
  ],
];

function findDegColumns(columns: string[]) {
  const names = columns.map((column) => column.trim().toLowerCase());
  const gene = names.findIndex((name) =>
    ['gene', 'symbol', 'gene_name', 'gene_id', 'id', 'gene_symbol'].includes(name),
  );
  for (const [effects, adjusted] of statisticPairs) {
    const effect = names.findIndex((name) => effects.includes(name));
    const adjustedP = names.findIndex((name) => adjusted.includes(name));
    if (effect < 0 || adjustedP < 0) continue;
    // Unnamed index columns are common in exported data frames.
    const index = gene >= 0 ? gene : 0;
    if (index !== effect && index !== adjustedP) return { gene: index, effect, adjustedP };
  }
  return null;
}

export function isDegTable(columns: string[]): boolean {
  return findDegColumns(columns) !== null;
}

export function parseDegTable(columns: string[], rows: string[][]): GenePoint[] {
  const indices = findDegColumns(columns);
  if (!indices) return [];

  const results: GenePoint[] = [];
  for (const row of rows) {
    const gene = row[indices.gene]?.trim();
    const effectText = row[indices.effect]?.trim();
    const adjustedText = row[indices.adjustedP]?.trim();
    if (!gene || !effectText || !adjustedText) continue;
    const effect = Number(effectText);
    const adjustedP = Number(adjustedText);
    if (!Number.isFinite(effect) || !Number.isFinite(adjustedP) || adjustedP < 0 || adjustedP > 1) continue;

    results.push({
      gene,
      effect,
      adjustedP,
      negLog10AdjustedP: -Math.log10(Math.max(adjustedP, 1e-50)),
      effectLabel: columns[indices.effect].trim(),
      adjustedPLabel: columns[indices.adjustedP].trim(),
    });
  }
  return results;
}
