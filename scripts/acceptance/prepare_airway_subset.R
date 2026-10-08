# Local acceptance-fixture preparation only. It uses no result-dependent filtering.
# The exact Bioconductor airway assay object is retained in ../raw/ unchanged.
args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 2) stop('usage: prepare_airway_subset.R <airway.RData> <output-dir>')
source_path <- args[[1]]
out_dir <- args[[2]]
dir.create(out_dir, recursive = TRUE, showWarnings = FALSE)
load(source_path)
if (!exists('airway')) stop('airway object not found')

# Read serialized slots through base-R attributes: the fixture image intentionally has
# no Bioconductor packages. These are the storage fields of the saved source object.
a <- attributes(airway)
counts <- attributes(attributes(a[['assays']])[['data']])[['listData']][['counts']]
gene_id <- attributes(attributes(a[['rowRanges']])[['partitioning']])[['NAMES']]
col_data <- attributes(a[['colData']])
if (!is.matrix(counts) || storage.mode(counts) != 'integer' ||
    nrow(counts) != 63677L || ncol(counts) != 8L || length(gene_id) != nrow(counts)) {
  stop('unexpected airway source dimensions or non-integer counts')
}
if (anyDuplicated(gene_id) || any(rowSums(counts) < 0L)) stop('invalid gene IDs or counts')

# Fixed smoke-test subset: the 2,000 greatest total raw counts across all eight
# samples. This is group-blind abundance filtering; ties break by Ensembl ID. It is
# not effect-, p-value-, or adjusted-p-value based. Inferential claims are limited to
# this predeclared 2,000-gene universe, not the full transcriptome.
total_count <- rowSums(counts)
keep <- order(-total_count, gene_id, method = 'radix')[seq_len(2000L)]
keep <- keep[order(gene_id[keep], method = 'radix')]
subset_counts <- counts[keep, , drop = FALSE]
colnames(subset_counts) <- col_data[['listData']][['Run']]
rownames(subset_counts) <- gene_id[keep]

metadata <- data.frame(
  sample_id = as.character(col_data[['listData']][['Run']]),
  donor_id = as.character(col_data[['listData']][['cell']]),
  dexamethasone = ifelse(as.character(col_data[['listData']][['dex']]) == 'trt', 'treated_1uM_18h', 'untreated'),
  stringsAsFactors = FALSE,
  check.names = FALSE
)
if (!identical(metadata$sample_id, colnames(subset_counts)) ||
    any(table(metadata$donor_id) != 2L) ||
    any(table(metadata$dexamethasone) != 4L) ||
    any(table(metadata$donor_id, metadata$dexamethasone) != 1L)) {
  stop('unexpected paired airway design')
}
write.csv(data.frame(gene_id = rownames(subset_counts), subset_counts, check.names = FALSE),
          file.path(out_dir, 'rna_raw_counts_top2000.csv'), row.names = FALSE, quote = FALSE)
write.csv(metadata, file.path(out_dir, 'rna_sample_metadata.csv'), row.names = FALSE, quote = FALSE)
writeLines(c(
  'Fixture: Bioconductor airway package, saved assay object.',
  'Rows: exactly 2,000 Ensembl gene IDs selected before analysis by descending total raw count across all 8 samples (ties: gene ID).',
  'All columns are integer raw gene-level counts. No normalization, log transform, p-value, effect size, or adjusted p-value affected selection.',
  'Design: 4 donor cell lines, each measured untreated and after dexamethasone (1 uM, 18 h); paired donor blocking is required.',
  'Scope warning: FDR and discovery statements apply only to this predeclared 2,000-gene smoke-test universe, not the full airway transcriptome.'
), file.path(out_dir, 'README.txt'))
