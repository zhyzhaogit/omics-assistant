---
name: rna-count-output-review
description: 对照样本单、注释版本和分配统计核验 RNA 计数产物。RNA-seq count matrix and featureCounts summary reconciliation.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 已导出的列名及列和、样本与文库清单、分配质控摘要、参考与注释版本，离线表格环境
aliases: 片段,已分配片段,基因计数,分配总数,assigned totals,column sums,RNA count,read assignment,计数矩阵,样本列,计数文件,分配率,分配摘要,文库清单,注释版本,列和,featureCounts,assigned reads,fragment counts,count matrix,annotation release,library manifest
---
# 测序计数产物核验

## 列与文库的关系

从已生成的计数文件摘要识别样本列，排除长度和坐标等注释列。将列名、文库号、样本号和质控报告中的名称做对应表，列出孤立列、重名列及未覆盖文库。一个样本多文库时核对已有合并记录，防止合并列和分列同时入总数。逐列核对物种、参考组装、注释发布号、计数层级及特征集合版本。

## 分配数能否与列和对账

先从报告确认单位为读段或片段。仅当每个计数单位恰分配一次、所有被分配特征均保留、数值未经归一化时，才要求原始列和等于 Assigned。多重归属、分数权重或删行都需单独解释差额。互斥且穷尽的状态表可用 Assigned 除以各状态总数复核分配率，分母为零时记缺失。

交付每文库的清单对应、分配率、列和差值及版本冲突表。单位不明时停止比较总量；组装或注释不一致时停止认定各列可合并。仅有归一化摘要时列出能核对的样本与版本信息。

**正例** 清单两文库对应两列，均为同版注释下唯一归属的片段计数。甲列和 800，已分配 800、未分配 200；乙列和 450，已分配 450、未分配 50。差值均为零，分配率为 80% 和 90%。

**反例** 清单为 L1、L2，导出列为 L1、L1。即使两列加总与质控总数相等，仍有一列重复且 L2 缺失，停止样本级核验。

方法依据：[Subread 团队的 featureCounts 输出与分配定义](https://subread.sourceforge.net/featureCounts.html)。
