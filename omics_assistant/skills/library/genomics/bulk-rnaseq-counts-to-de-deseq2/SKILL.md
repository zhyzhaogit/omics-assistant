---
name: bulk-rnaseq-counts-to-de-deseq2
description: 原始计数差异表达与对照方向核验。Check bulk RNA-seq counts and fit DESeq2 contrasts.
license: Apache-2.0
version: 1.0.1
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: analysis
requirements: 原始计数与分组表、明确的对照方向及 DESeq2 或 PyDESeq2 环境
aliases: 原始计数,计数矩阵,差异表达,差异基因,转录组差异分析,负二项,DESeq2,PyDESeq2,raw counts,read counts,differential expression,bulk RNA-seq,log2 fold change,padj,原始读数,表达差异,转录组计数,raw count matrix,differentially expressed genes,gene-level contrast,count data,配对计数,RNA counts,paired counts,reference group,DESeq2 contrast
---
# 计数型差异表达

仅分析已有计数表。先核对来源和单位，直接输入须为非负、有限的原始整数计数。整数外观不足以证明来源。TPM、FPKM、CPM、对数值及其取整结果均停止计数拟合。估计计数需核验规范导入记录及相应长度校正方式（如 tximport），缺依据时索取原始计数或完整导入对象。

## 比较与拟合

- 要求唯一基因和样本 ID。计数样本与元数据必须一一对应，按 ID 重排。R DESeq2 用基因 × 样本，PyDESeq2 用样本 × 基因。核对组别、独立重复、批次、配对和参照组。空文库、配对缺失、完全混杂、无残差自由度或缺少生物学重复时暂停推断。
- 两组独立比较可用 `~ group`，完整配对用 `~ subject + group`。有批次时核对加入批次后的设计矩阵满秩。明确 contrast 为 group、目标组、参照组。正 log2FoldChange 代表目标组较高。
- 记录实际 R/DESeq2 或 Python/PyDESeq2 版本、设计、大小因子估计、离散度拟合及异常值处理。负二项 GLM 可用 Wald 检验。拟合失败或缺包时报告原因。双引擎 logCPM 协议的检验结果不能标作 DESeq2。

## 复算

导出基因 ID、baseMean、log2FoldChange、lfcSE、stat、pvalue、padj 和过滤原因。列出输入、有效检验、参与校正、达标基因数及阈值。区分全零、离群屏蔽、独立过滤产生的缺失。按原过滤掩码对参与校正的 p 值重算 Benjamini–Hochberg (BH)，保留缺失项。若做收缩，另列估计。简单两组未收缩双侧检验交换参照后，效应应反号，p 值应一致。

复算例：参与 BH 的 p 值为 0.18、0.015、0.09、0.12 时，按原顺序得到 0.18、0.06、0.16、0.16。将 m 个有效 p 值升序排列，按从 1 开始的排名 i 计算 min(1, m × pᵢ / i)，由末位向首位取累计最小值，最后还原基因顺序。

方法依据：[Bioconductor · DESeq2 输入、设计和结果说明](https://bioconductor.org/packages/release/bioc/vignettes/DESeq2/inst/doc/DESeq2.html)。
