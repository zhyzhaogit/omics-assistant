---
name: molecular-property-admet
description: 审查已测分子性质的单位、限定符、缺失与数据库来源。Measured ADMET data, unit harmonization and provenance.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 已测性质摘录、单位字典、数据版本和参考来源，离线表格环境
aliases: 分子性质,实测性质,量纲换算,第三方参考,检出限,性质数据库,限定符,ADMET,measured properties,unit conversion,ChEMBL,qualifiers,reference data
---
# 已测分子性质表的数据口径

按数据库版本、记录来源、终点定义、原单位、关系符号和汇总类型建立字段对照。原研究实测汇总、第三方整理值和计算估计各占一栏。保留原文表号及数据库记录标识，追踪不同库是否转录了同一研究。

## 核对单位、缺失与适用范围

在同一物理量内同时保留原值、换算因子和标准值。质量浓度与物质的量浓度之间若缺少已确认的相对分子质量及计量基准，停止换算。对数尺度要明确底数和参照单位。不同条件下定义的性质即便单位一致也分层展示。

统计确切值、上限、下限、区间、空白及未测数量，按原表脚注处理特殊码。带小于号的数保留为上界。对于只给边界的记录，暂停把它们当作精确观测计算均值。按来源报告可比条目占比和确切值范围，写清统计覆盖的条件和资料空白。

交付原始到标准字段映射、缺失分布、来源追溯及不可合并清单。若第三方记录查不到原报告，注明仅核对了数据库转录层。

正例：同一性质的两个来源分别报告 0.8 mg/L 和 800 μg/L，标准化后数值一致。二者引用同一原表时仅有一份独立证据。

反例：五条记录中两条为“<2”、一条空白、两条为确切值。把前三条全部填零并报告五条实测均值，应退回并区分两条上限与一条缺失。

方法依据：[Papadatos 等，2015，ChEMBL 数据整理与质量标记](https://pubmed.ncbi.nlm.nih.gov/26201396/)。
