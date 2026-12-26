---
name: deconvolution-bulk-rnaseq
description: 复核组织组成反卷积的细胞比例、参考集覆盖和拟合残差。Review bulk RNA-seq deconvolution fractions and residuals.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 已导出的组成估计、参考集说明、残差摘要和数值精度，离线表格核查
aliases: 反卷积,去卷积,细胞比例,组织组成,组成估计,拟合残差,参考矩阵,混合样本,deconvolution,cell fractions,mixture proportions,signature matrix,fit residuals,CIBERSORT
---
# 组织组成估计的尺度与拟合检查

先从方法说明判断输出属于全样本比例、某个子集内的相对比例、未归一化得分还是 RNA 贡献份额。为每张表登记单位、参考集版本、组织来源、覆盖类别、未分配项和拟合尺度。报告中的相对份额不能直接换算成组织中的绝对细胞数。

## 合计偏差有多大

逐样本检查有限值、负数、超界和缺列。仅对互斥且穷尽的组成检查总和为 1 或 100%。若 k 项都四舍五入到小数点后 d 位，允许的总舍入误差最多为 k×0.5×10⁻ᵈ，单位沿用原表。保留原值和偏差，单列参考集未覆盖类别。参考中合并的类别与其子类不能重复计入总量。

复核论文给出的残差定义、观测数、权重与尺度。若有相同尺度的未加权残差平方和及条目数 n，按平方和除以 n 后开方核对 RMSE。低残差仅说明已报告模型拟合情况。交付样本偏差表、参考适用性说明和残差摘要。缺少归一化定义时停止总和判定，缺残差时标为拟合未核实。

正例：完整组成报告为 0.33、0.33、0.33，保留两位小数，总偏差 0.01 在 0.015 内。残差平方和 0.08，n=8，RMSE 为 0.1。

反例：三类全样本比例为 0.65、0.42、0.08，合计 1.15，超出同一舍入界。不能重新归一化后声称原表合格。

依据：[Avila Cobos 等，2020，组织组成估计的基准比较](https://doi.org/10.1038/s41467-020-19015-1)。
