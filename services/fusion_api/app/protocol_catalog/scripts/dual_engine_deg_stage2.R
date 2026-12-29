raw <- read.csv(".scratch/contrast_counts.csv", check.names = FALSE, colClasses = "character", na.strings = NULL)
genes <- raw[[1]]
counts <- as.matrix(raw[, -1, drop = FALSE])
storage.mode(counts) <- "double"
group <- scan(".scratch/test_group.csv", what = integer(), quiet = TRUE)
stopifnot(ncol(counts) == length(group), all(group %in% 0:1), sum(group == 1) >= 2, sum(group == 0) >= 2)
stopifnot(all(is.finite(counts)), all(counts >= 0), all(colSums(counts) > 0))
lcpm <- log2(sweep(counts, 2, colSums(counts), "/") * 1e6 + 1)
test <- lcpm[, group == 1, drop = FALSE]
ref <- lcpm[, group == 0, drop = FALSE]
lfc <- rowMeans(test) - rowMeans(ref)
pval <- vapply(seq_along(genes), function(i) {
  # Keep zero or numerically unresolved pooled standard errors in the BH family.
  x <- test[i, ]
  y <- ref[i, ]
  nx <- length(x)
  ny <- length(y)
  pooled <- ((nx - 1) * var(x) + (ny - 1) * var(y)) / (nx + ny - 2)
  se <- sqrt(pooled * (1 / nx + 1 / ny))
  if (se <= 10 * .Machine$double.eps * max(abs(mean(x)), abs(mean(y)))) return(1)
  t.test(x, y, var.equal = TRUE, alternative = "two.sided")$p.value
}, numeric(1))
stopifnot(all(is.finite(pval)))
out <- data.frame(gene = genes, log2FoldChange_r = lfc, pvalue_r = pval, padj_r = p.adjust(pval, method = "BH"))
write.csv(out[order(out$padj_r), ], "results/r_de_results.csv", row.names = FALSE)
cat(sprintf("R pooled logCPM t-test with BH adjustment: %d genes.\n", nrow(out)))
cat(sprintf('OMICS_VERSIONS={"r":"%s"}\n', as.character(getRversion())))
