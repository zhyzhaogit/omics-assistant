---
name: degradation-study-claims-review
description: 回查降解研究文献的原始表格、计量尺度和引文强度。Degradation claim audit against published tables.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 已发表降解研究的结果表、脚注、引用句及版本，需可见分母和尺度说明，可离线审阅
aliases: 降解研究,降解论文,降解结论,降解文献,降解数据,剩余比例,相对降幅,降解主张,degradation claim,degradation paper,reported reduction,remaining fraction,original table
---
# 降解研究文献审阅

先逐字保留需要核对的数字、方向词和限定词。限定在原论文已报告的汇总结果，审查转述是否改变了作者给出的含义。

## 从引文回到表格

1. 找到首次给出数值的论文，记录 DOI、表号、行列交点、脚注及勘误。若综述同时引用多篇论文，逐个数字指定出处。将作者原有的单位和参照值抄入核验表。
2. 区分剩余比例、相对下降和两个比例的百分点差。只有表注明确以相同参照归一到 100% 时，才可用 100% 减剩余比例核对转述的降幅。对区间取补数时上下界顺序反转。
3. 分开核对均值、中位数、最大值和单个图例。若表中只列汇总变化，结论限于该指标和原报告范围。独立的机制判断、因果措辞和总体适用性分别要求相应出处。

## 交付与停止

输出「引用句｜原表坐标｜原始列义｜转述计算｜结论强度｜订正句」。脚注未说明参照、单位冲突或只见示意图时，保留原文表述，停止换算与精确数值确认。

## 核验示例

- 正例（模拟表）　表 3 注明参照为 100%，剩余比例 72%，区间 67% 至 77%。转述为下降 28%，对应区间 23% 至 33%，方向和端点均一致。
- 反例（模拟表）　同一列写“剩余 72%”，摘要转述为“下降 72%”。引文颠倒了列义。

## 一手出处

[Weissgerber 等，PLOS Biology 2015，图 1](https://doi.org/10.1371/journal.pbio.1002128) 展示相同摘要图可对应不同分布。[NLM 勘误记录说明](https://www.nlm.nih.gov/bsd/policy/errata.html) 用于确认表格更正。
