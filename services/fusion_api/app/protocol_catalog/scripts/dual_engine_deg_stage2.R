
params_lines <- readLines(".protocol_params.json", warn = FALSE)
raw_json <- paste(params_lines, collapse = "\n")
extract_str <- function(key, fallback) {
  m <- regmatches(raw_json, regexpr(paste0('"', key, '"\\s*:\\s*"[^"]*"'), raw_json))
  if (length(m) == 0 || nchar(m) == 0) return(fallback)
  sub(paste0('^"', key, '"\\s*:\\s*"([^"]*)"$'), "\\1", m)
}
matrix_path <- extract_str("matrix_path", "uploads/counts_matrix.csv")
meta_path <- extract_str("metadata_path", "uploads/sample_metadata.csv")
cond_col <- extract_str("condition_col", "condition")
test_lvl <- extract_str("test_level", "treated")
ref_lvl <- extract_str("ref_level", "control")

counts <- read.csv(matrix_path, row.names = 1, check.names = FALSE)
meta <- read.csv(meta_path, row.names = 1, check.names = FALSE)
if (all(rownames(counts) %in% rownames(meta)) && !all(colnames(counts) %in% rownames(meta))) {
  counts <- as.data.frame(t(counts))
}
common <- intersect(colnames(counts), rownames(meta))
counts <- counts[, common, drop = FALSE]
meta <- meta[common, , drop = FALSE]
grp <- as.character(meta[[cond_col]])

lib <- pmax(colSums(counts), 1)
lcpm <- log2(t(t(counts) / lib) * 1e6 + 1.0)
idx_t <- which(grp == test_lvl)
idx_r <- which(grp == ref_lvl)

genes <- rownames(lcpm)
lfc <- numeric(length(genes))
pval <- numeric(length(genes))
for (i in seq_along(genes)) {
  vt <- as.numeric(lcpm[i, idx_t])
  vr <- as.numeric(lcpm[i, idx_r])
  lfc[i] <- mean(vt) - mean(vr)
  tt <- tryCatch(t.test(vt, vr, var.equal = TRUE), error = function(e) list(p.value = 1.0))
  pval[i] <- ifelse(is.na(tt$p.value), 1.0, tt$p.value)
}
padj <- p.adjust(pval, method = "BH")
out <- data.frame(gene = genes, log2FoldChange_r = lfc, pvalue_r = pval, padj_r = padj)
out <- out[order(out$padj_r), ]
dir.create("results", showWarnings = FALSE)
write.csv(out, "results/r_de_results.csv", row.names = FALSE)
cat(sprintf("R engine completed BH-adjusted differential testing on %d genes.\n", nrow(out)))
