export interface EnrichedTerm {
  term: string;
  database?: string;
  pvalue: number;
  padj: number;
  neg_log10_padj: number;
  count: number;
  geneRatio?: number;
  genes: string[];
}

export function isEnrichmentTable(columns: string[]): boolean {
  if (!columns || columns.length < 2) return false;
  const lowerCols = columns.map((c) => c.toLowerCase().trim());

  const hasTerm = lowerCols.some(
    (c) =>
      c === "term" ||
      c === "description" ||
      c === "pathway" ||
      c === "pathway_name" ||
      c.includes("pathway") ||
      c.includes("term") ||
      (c === "name" && lowerCols.some((other) => other.includes("gene") || other.includes("count")))
  );

  const hasPvalOrFdr = lowerCols.some(
    (c) =>
      c === "padj" ||
      c === "p.adjust" ||
      c === "adjusted p-value" ||
      c === "adj_p_val" ||
      c === "adj.p.val" ||
      c === "fdr" ||
      c === "qvalue" ||
      c.includes("padj") ||
      c.includes("adjusted") ||
      c === "pvalue" ||
      c === "p-value" ||
      c === "p_value"
  );

  // Exclude DEG tables (which have log2fc / logfc)
  const isDeg = lowerCols.some(
    (c) => c.includes("log2foldchange") || c === "log2fc" || c === "logfc" || c === "deseq2_log2fc"
  );

  return hasTerm && hasPvalOrFdr && !isDeg;
}

export function parseEnrichmentTable(columns: string[], rows: string[][]): EnrichedTerm[] {
  if (!isEnrichmentTable(columns) || !rows || rows.length === 0) {
    return [];
  }

  const lowerCols = columns.map((c) => c.toLowerCase().trim());

  // Find Term column
  let termColIdx = lowerCols.findIndex(
    (c) =>
      c === "term" ||
      c === "description" ||
      c === "pathway" ||
      c === "pathway_name" ||
      c.includes("pathway") ||
      c.includes("term")
  );
  if (termColIdx === -1) {
    termColIdx = lowerCols.findIndex((c) => c === "name" || c === "id");
    if (termColIdx === -1) termColIdx = 0;
  }

  // Find FDR/padj column
  let fdrColIdx = lowerCols.findIndex(
    (c) =>
      c === "adjusted p-value" ||
      c === "p.adjust" ||
      c === "padj" ||
      c === "fdr" ||
      c === "qvalue" ||
      c === "adj.p.val" ||
      c === "adj_p_val" ||
      c.includes("adjusted")
  );
  if (fdrColIdx === -1) {
    fdrColIdx = lowerCols.findIndex((c) => c === "p-value" || c === "pvalue" || c === "p_val");
  }

  // Find pvalue column (if separate)
  const pvalColIdx = lowerCols.findIndex(
    (c) => c === "p-value" || c === "pvalue" || c === "p_val" || c === "p"
  );

  // Find Count / Overlap column
  const countColIdx = lowerCols.findIndex(
    (c) => c === "count" || c === "overlap" || c === "size" || c.includes("count")
  );

  // Find Gene Ratio column
  const geneRatioColIdx = lowerCols.findIndex(
    (c) => c === "generatio" || c === "gene_ratio" || c === "ratio"
  );

  // Find Genes column
  const genesColIdx = lowerCols.findIndex(
    (c) => c === "genes" || c === "geneid" || c === "gene_id" || c === "leading_edge" || c === "overlap_genes"
  );

  // Find Database / Gene_set column
  const dbColIdx = lowerCols.findIndex(
    (c) => c === "gene_set" || c === "database" || c === "category" || c === "source"
  );

  const terms: EnrichedTerm[] = [];

  for (let i = 0; i < rows.length; i++) {
    const row = rows[i];
    const termRaw = (row[termColIdx] ?? `Term_${i + 1}`).trim();
    if (!termRaw) continue;

    const fdrRaw = parseFloat(row[fdrColIdx] ?? "");
    const pvalRaw = pvalColIdx !== -1 ? parseFloat(row[pvalColIdx] ?? "") : fdrRaw;

    const padj = !isNaN(fdrRaw) ? fdrRaw : 0.05;
    const pvalue = !isNaN(pvalRaw) ? pvalRaw : padj;
    const clampedPadj = Math.max(padj, 1e-30);
    const neg_log10_padj = parseFloat((-Math.log10(clampedPadj)).toFixed(2));

    // Parse count and gene ratio
    let count = 0;
    let geneRatio: number | undefined = undefined;

    if (countColIdx !== -1 && row[countColIdx]) {
      const countValStr = row[countColIdx].trim();
      if (countValStr.includes("/")) {
        const [num, den] = countValStr.split("/").map((v) => parseFloat(v));
        if (!isNaN(num)) {
          count = num;
          if (!isNaN(den) && den > 0) geneRatio = parseFloat((num / den).toFixed(3));
        }
      } else {
        const parsed = parseInt(countValStr, 10);
        if (!isNaN(parsed)) count = parsed;
      }
    }

    if (geneRatio === undefined && geneRatioColIdx !== -1 && row[geneRatioColIdx]) {
      const ratioStr = row[geneRatioColIdx].trim();
      if (ratioStr.includes("/")) {
        const [num, den] = ratioStr.split("/").map((v) => parseFloat(v));
        if (!isNaN(num) && !isNaN(den) && den > 0) geneRatio = parseFloat((num / den).toFixed(3));
      } else {
        const parsed = parseFloat(ratioStr);
        if (!isNaN(parsed)) geneRatio = parsed;
      }
    }

    // Parse genes
    let genes: string[] = [];
    if (genesColIdx !== -1 && row[genesColIdx]) {
      const rawGenes = row[genesColIdx].trim();
      const delimiter = rawGenes.includes(";") ? ";" : rawGenes.includes("/") ? "/" : ",";
      genes = rawGenes
        .split(delimiter)
        .map((g) => g.trim())
        .filter((g) => g.length > 0);
      if (count === 0 && genes.length > 0) {
        count = genes.length;
      }
    }

    const database = dbColIdx !== -1 ? row[dbColIdx]?.trim() : undefined;

    terms.push({
      term: termRaw,
      database,
      pvalue,
      padj,
      neg_log10_padj,
      count: count || 1,
      geneRatio,
      genes,
    });
  }

  // Sort by statistical significance (ascending padj, descending -log10 padj)
  terms.sort((a, b) => a.padj - b.padj);

  return terms;
}
