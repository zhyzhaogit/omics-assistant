---
name: indication-evidence-review
description: 追溯适应证说法与已发表临床结果的对应关系。Indication evidence, trial phase and reported endpoints.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 适应证陈述、注册版本和论文结果表或摘要，离线文献阅读环境
aliases: 适应证证据,适应症综述,适应证拓展,研究假设,临床终点,结果披露,老药新用,indication review,repurposing,drug repurposing,reported outcomes,subgroup claim
---
# 适应证证据综述

逐句拆出疾病定义、入组范围、比较组、结局、观察时点和所称研究阶段。先查文献所列登记号，再对照注册记录的队列、阶段及主要结局版本。一个登记号下的不同病种队列分别记录。阶段沿用原始表述，保留联合分期或不适用。

## 把适应证陈述追到原始结果

给每句标注假设、计划观察、已报告汇总结果或后续解释。摘录可定位的表号、分析集、组别分母、效应量及区间。逐项比对预先声明的主要终点与事后亚组，核对结果发布日期是否晚于综述截止日。记录相反结果和未披露项。

交付逐条陈述到登记号、原文及支持范围的映射。若只见注册计划，停在计划层。原文无法区分目标亚组时，列出缺失分母，暂停对该亚组的效果判断。

## 核验示例

- 正例　注册为 II 期，表 2 单列目标队列 30 人，其中 9 人达到指定结局。可摘录该队列 9/30，注明时点及单组设计。
- 反例　原文只给混合人群 120 人的结果，摘要将比例套用于其中 12 人的小组。该小组缺少独立分子，标为证据不足。

依据　[ClinicalTrials.gov 结果字段与分析组定义](https://www.clinicaltrials.gov/policy/results-definitions) · [研究记录阅读说明](https://clinicaltrials.gov/study-basics/how-to-read-study-record)
