---
name: signature-reversal-lincs
description: 核对公开表达签名的方向、版本和标识映射损失。LINCS L1000 and CMap connectivity score interpretation.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: reference
requirements: 已发布的签名得分摘要、版本号、对照定义和映射计数，可离线查阅原文或数据说明
aliases: 表达签名,反向关联,负连通分数,公共表达谱,映射损失,对照方向,LINCS,L1000,CMap,connectivity score,signature reversal,landmark genes,mapping coverage
---
# 公共表达谱相关统计

## 追溯现成分数

从发布记录抄录资源名、版本、签名编号、汇总层级和得分列。记录查询对比的分子与分母、参考签名方向、原文对正负号的定义。区分普通相关系数、标准化连接分数及相对参考分布的 τ。负 τ 的绝对值不能直接解释成逆转百分比或显著性概率。

## 映射核验

分别对原报告的两组方向核对输入唯一标识数、唯一可用数、无映射数和歧义数。先确认各类互斥，再以各方向输入数为分母算覆盖率。重复别名折叠前后的记录数分列；同一标识落入相反方向时查原文如何处理。标明直接测量与推断条目的口径，避免跨版本混算。

交付出处与分数定义卡、双向覆盖表和受限结论。无资源版本或方向约定时停止判读正负号。只有相似性摘要时只能复述该对比的统计关联，不能外推为实际效果。

**正例** 一份固定版本报告明确规定负分表示相反方向。上行 50 项中 45 项唯一匹配，5 项无映射；下行 40 项中 24 项唯一匹配，16 项无映射。覆盖率分别为 90% 与 60%，负分需同时注明下行缺失较多。

**反例** 两表分别采用甲相对乙、乙相对甲，其中一表只写“score”，未给量表定义。即使数值一正一负，也无法据此判定两项研究相互矛盾。

方法依据：[Subramanian 等，2017，L1000 与 Connectivity Map 原始论文](https://doi.org/10.1016/j.cell.2017.10.049)。
