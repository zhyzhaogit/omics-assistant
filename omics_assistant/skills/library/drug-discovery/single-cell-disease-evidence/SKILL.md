---
name: single-cell-disease-evidence
description: 复核单细胞疾病研究的独立供体、队列重叠与关联证据。Single-cell disease evidence, donor replication and pseudoreplication.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 论文及研究与供体交叉计数、已发表效应摘要，离线阅读和表格环境
aliases: 单细胞疾病证据,独立供体,供体重叠,伪重复,病例对照研究,疾病关联,单细胞论文,single-cell disease,donor overlap,independent donors,pseudoreplication,cell-level inference
---
# 单细胞疾病研究的供体证据

只使用已发表汇总和研究间重叠说明。按研究编号列出队列来源、病例和对照独立供体数、重复访视或组织份数、细胞总数、进入各项比较的供体数。记录同一公开队列在不同论文中的别名。核查病例与对照是否来自相同受试者的配对样本，或由不同供体组成。

## 对齐推断单位

把细胞计数作为资料覆盖信息。查看原报告的效应和区间是否考虑供体内相关，区分逐细胞检验、供体层汇总和含供体效应的分析。对各亚组核实实际贡献数据的供体数，避免把全队列人数套到每一行。研究间有重叠时按已披露交集核算，无法确认时报告人数范围及假设。

分开记录细胞组成比例差异与同类细胞内的统计差异。核对效应方向、参照组、调整项及多重比较范围。若疾病分组和资料批次完全重合，标记来源混杂。观察关联仅支持所报告的群体、时间和比较范围。

交付研究与队列对应表、独立供体计数、每条结论的推断单位及证据局限。仅有细胞数时停止推断供体层精度。重复使用同一数据的文章列为再分析。

正例：甲文 12 位供体、乙文 10 位，明确共有 4 位，合计 18 位独立供体。若乙文某项仅含 6 位供体，该项仍按 6 位审阅。

反例：病例与对照各来自 1 位供体，各有 5000 个细胞。把 10000 个细胞写成 10000 个独立受试者并推断人群病因，证据不足。

方法依据：[Squair 等，2021，单细胞研究中忽略生物学重复的影响](https://doi.org/10.1038/s41467-021-25960-2)。
