---
name: drug-bioactivity-chembl
description: 核对 ChEMBL 公开活性记录的重复、单位和关系符。Bioactivity curation, standard units and censored values.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: reference
requirements: 固定的活动记录响应、版本号、字段释义与失败日志，离线 JSON 或 CSV
aliases: 活性记录,活性数据清洗,关系符,浓度单位,检测限,标准值,ChEMBL,bioactivity records,activity_id,standard_relation,standard_units,potential_duplicate
---
# 公开活性记录整理

将响应版本、筛选条件、页位置和返回状态写入来源表。核对每条 activity_id、文献号、测量记录号及 standard_type。相同版本、相同活动编号、字段完全相同才折叠重传。不同编号即使数值一致也保留，另标 potential_duplicate 和有效性注释，核对引文后再判定。

## 保存活性记录的原始含义

将原始值、单位和关系符与 standard_value、standard_units、standard_relation 并排保存。只在同类量纲内换算，正比例换算保持不等号方向。分列等值、只有上界或下界的数值、文本结果和缺项。只用等值计算描述性分布并注明分母，单列限值记录数。不同终点分别汇总。

交付可追溯的单位对照、重复与冲突清单、各页成功和失败数。缺字段定义、关系符不明、同号数值冲突时暂停该组汇总。响应失败只说明该页未知。

## 核验示例

- 正例　同号的两行均为 <0.2 µM，统一后保留一条 <200 nM，限值数 1，等值数 0。
- 反例　将 >500 nM 和 100 nM 当成两个确切观测值，报均值 300 nM。前者只有下界，均值无法确定。

依据　[ChEMBL 团队关于活性数据整理与质量的原始论文](https://pmc.ncbi.nlm.nih.gov/articles/PMC4607714/)
