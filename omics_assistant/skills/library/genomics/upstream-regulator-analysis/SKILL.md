---
name: upstream-regulator-analysis
description: 逐条核对既有上游调控预测与论文证据，判别独立验证。Upstream regulator predictions and citation audit.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 已发表预测摘要、原文引用及图表定位、数据来源与重叠说明，可离线审阅
aliases: 调控主张,循环引证,regulator claim,circular citations,上游调控,调控证据,预测方向,独立验证,引用错配,循环引用,调控网络,upstream regulator,activation z-score,IPA,causal network,independent evidence,citation audit
---
# 调控证据审阅

## 把一条主张拆成可核对的字段

从现成结果摘录匿名条目号、对比方向、统计量名称、背景范围及原作者的限定词。逐条回到引用论文的图号、面板或补充表，记录研究对象、比较基准、实际测量的终点及报告方向。复述引用链时追到原始数据出处。综述中的示意图只能作为定位线索。

## 区分证据等级

- 对报告中已有的集合重叠检验和方向一致性分数分别核对解释。重叠检验回答集合相交程度，方向得分依赖模型及既有关系注释。两列都支持同一条目时仍来自同一分析。
- 对照预测所用资料、知识库引用和验证论文的数据编号、样本来源、纳入时段。标记同数据再分析、独立资料中的关联、独立且直接对应原主张的证据及相反发现。方向一致但终点不同的资料列为间接支持。

交付“主张—原文位置—实测内容—独立性—判定”对照表。找不到原文时标为待查；样本重叠不清时暂停独立验证认定。只评价已发表证据能支持的措辞。

**正例** 摘要称“预测方向在另一队列的同一统计终点上重现”。原文表 2 和独立论文表 S3 分别列同向估计 0.4、0.3，对比定义相同且两队列无重叠。可接受方向重现，机制仍待证。

**反例** 两篇论文分别给出重叠检验和方向分数，均引用同一批样本，第二篇又回引第一篇示意图。独立验证队列为 0，撤回“两次独立验证”的表述。

方法依据：[Krämer 等，2014，网络预测及评分方法原文](https://doi.org/10.1093/bioinformatics/btt703)。
