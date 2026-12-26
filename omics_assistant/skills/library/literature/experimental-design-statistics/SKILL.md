---
name: experimental-design-statistics
description: 研究设计与统计审查，核实独立重复、配对和批次混杂。Review study design, replication and estimable contrasts.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 样本与个体标识、组别、比较方向及适用的批次和配对信息
aliases: 研究设计,实验设计,统计审查,独立样本,生物学重复,技术重复,配对,批次混杂,对照方向,study design,experimental design,paired samples,confounding,batch effects,biological replicates,design matrix,样本信息表,批次效应,混杂,完全混杂,效应可估计,样本单,分组设计,组别效应,设计矩阵,sample sheet,confounders,batch effect,paired design,confounded factors
---
# 研究设计与统计审查

审查已有样本表和分析方案。先确定结局、独立观察单位、样本 ID、个体 ID、组别、目标减参照方向，以及适用的批次、时间点和配对键。列出缺列、重复键、空值及剔除理由。缺少决定分组或配对的证据时暂停相应比较，禁止按行序配对。

## 可估计性

1. 分组报告记录数、唯一个体数和技术重复数。技术重复按测量类型确定汇总规则。独立组应无个体交叉；配对比较按个体 × 条件交叉表核对，每个完整对各有一个有效值。列出缺对和多值，未经确认暂停配对检验。
2. 列出组别 × 批次表。用截距和去掉参照水平的指标列建立实际模型矩阵 X，报告行数 n、列数 p、秩 r、残差自由度 n−r。若组别与批次完全混杂，无法单独估计组效应。秩不足先定位别名列并核对目标对比，不能靠删掉批次宣称已校正。
3. 独立重复不足、完整对不足两对或无残差自由度时，仅给描述统计。连续结局独立两组可审查 Welch t 检验的适用性，配对则审查对内差值分布。记录效应单位、置信区间、检验族与多重校正方案，以及实际 Python/NumPy 或 R/stats 版本。

复算例：两个个体各有对照、目标各一次，目标减对照，设计为截距、个体指示、组别指示，n=4，r=3，残差自由度=1。若所有对照来自批次一、所有目标来自批次二，新增批次列与组别列相同，秩仍为 3。

方法依据：[Bioconductor · DESeq2 配对与非满秩设计](https://bioconductor.org/packages/release/bioc/vignettes/DESeq2/inst/doc/DESeq2.html)及[R stats · t.test](https://stat.ethz.ch/R-manual/R-devel/library/stats/html/t.test.html)。
