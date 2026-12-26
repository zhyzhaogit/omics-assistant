---
name: screen-study-evidence-review
description: 审阅已发表筛选研究的来源、纳入分母和报告局限。Screening study evidence and reported sample counts.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 已发表筛选研究的样本流程汇总、纳入说明、附表与来源标识，离线审阅
aliases: 筛选研究,筛选论文,筛选报告,筛选样本,纳入分母,筛选汇总,样本流转,筛选文献,screen study,screening paper,screen report,sample attrition,screening dataset
---
# 筛选研究证据审阅

审核论文所称的研究规模和证据覆盖面。只处理既有样本总数、资料来源与论文报告限制。先将图表中的人、样本、记录、比较次数和仅展示的条目分列。

## 核对样本流转

1. 记录原始研究标识、公开数据版本、主表和附表编号。若附表从其他资料库再分析而来，保留首发数据出处，并标出共享样本的文章。
2. 对每个阶段登记进入数、排除数、排除原因是否互斥及结果可用数。只有阶段单位不变且原因互斥时，才能直接相减。多项排除重叠时依据原文的唯一排除数核账。
3. 对照摘要与附表，注明分母用初始样本还是可分析样本。若只公布部分条目，列出未公开范围。区分个体数与多重比较数量，记录作者是否报告多重性处理，避免把比较数写成独立样本数。

## 交付与停止

交付阶段流转表、重叠来源、分母差额和可引用的规模描述。缺少排除交集时保留上下游报告数，停止归因差额。只见精选条目时停止推断完整研究中的比例。

## 核验示例

- 正例（模拟附表）　100 份样本，排除原因甲有 12 份、乙有 8 份，两者重叠 3 份且无其他排除。唯一排除 17 份，剩余 83 份，与表中一致。
- 反例（模拟附表）　20 份样本产生 400 条比较记录。摘要将规模写成 400 份独立样本，计数单位不符。

## 一手出处

[STROBE 官方清单](https://www.strobe-statement.org/checklists/) 第 13 项提供参与者流转的审阅框架，本文只借用其计数原则。多重比较表述参考 [Genovese 与 Wasserman，2002](https://academic.oup.com/jrsssb/article/64/3/499/7098517)。
