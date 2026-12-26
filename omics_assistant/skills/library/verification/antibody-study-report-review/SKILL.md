---
name: antibody-study-report-review
description: 核对抗体研究报告的原始出处、受试者分母、比例与区间。Antibody report denominators and uncertainty.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 已发布的抗体研究汇总表、图注与原文版本，能离线读取分子分母及区间说明
aliases: 抗体研究,抗体报告,抗体论文,抗体数据,抗体统计,抗体阳性率,抗体分母,抗体置信区间,antibody report,antibody study,antibody prevalence,antibody survey,antibody confidence interval
---
# 抗体研究报告审阅

将报告中每个百分比连同表号、行列、时间窗与脚注摘录。只使用原文已经汇总的数字。先弄清数字计的是人、访视还是样本，尤其留意同一人跨时间窗重复出现。

## 比例与不确定性

- 逐行列出入组人数、该时间窗可评估人数、结局人数与缺失人数。若缺失分类互斥且穷尽，才用加总核对人数流转。把缺失与已观察到的阴性分开。
- 对原文注明的粗比例，用同一行的分子除以有效分母，按展示小数位舍入。加权比例或调整估计须保留作者的估计口径，另列粗比例作参考。
- 抄录区间水平、方法和上下限，核对比例与百分数的尺度。重复访视和抽样权重会影响区间，只有汇总计数时无法确认这些处理。只给点估计的报告将精度记为未报告。

## 交付与停止

交付「原文定位｜计数单位｜原报值｜复核粗比例｜区间依据｜可支持表述」。遇到同一列混合人数与样本数、区间方法不明时，分别停止人群比例或区间复算，指出要补的脚注。

## 核验示例

- 正例（模拟表）　50 人入组，40 人可评估，其中 8 人符合报告定义。表注写“可评估者中 20%，区间未报告”，分母与精度说明一致。
- 反例（模拟表）　40 人提供 60 份记录，12 份阳性。摘要写“30% 的人阳性”，但缺少去重后阳性人数，无法成立。

## 一手出处

[STROBE 官方横断面研究清单](https://www.strobe-statement.org/checklists/) 第 13–16 项用于核对参与人数、缺失情况和估计精度。随机试验另见 [CONSORT 2010 说明，第 16、17 项](https://www.bmj.com/content/340/bmj.c869)。
