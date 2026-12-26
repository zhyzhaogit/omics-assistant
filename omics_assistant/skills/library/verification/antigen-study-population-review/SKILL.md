---
name: antigen-study-population-review
description: 审阅抗原研究报告的样本来源、人群代表性和证据层次。Antigen study population and cohort provenance.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 已发表的抗原研究人群表、样本来源注释和作者报告的队列关系，离线可读
aliases: 抗原研究,抗原论文,抗原报告,抗原人群,抗原样本,供者来源,人群代表性,独立人群,antigen study,antigen cohort,antigen evidence,donor population,population coverage
---
# 抗原研究证据审阅

围绕一句人群主张提问，例如“论文中的观察适用于哪些人”。只审阅群体层面的资料来源与证据范围，保留原文的人群名称。

## 划清证据层次

- 按来源机构或公共队列、招募时期、入选范围和取样框列出来源。分别记人数、标本数及重复采集信息。缺失的人口学信息标作未报告，禁止根据地区或姓名补推。
- 对每条主张标注证据出处，可用“资料库推断”“研究人群内观察”“独立人群重复观察”。这些标签只描述该句的来源。跨论文声称独立时需有去重、不同招募来源或作者明确的人群关系证据。
- 比较报告覆盖的人群与结论所指人群。列出未覆盖的年龄段、地区和来源类型。单中心便利样本即使有多个标本，也只支持该样本范围内的描述。

## 交付与停止

交付「主张｜队列出处｜人数与标本数｜证据层次｜外推边界」。缺供者对应关系时停止估算独立人数，缺抽样框时停止给出总体代表性判断。

## 核验示例

- 正例（模拟报告）　甲中心 36 名供者贡献 54 份标本，表注明确供者已去重。可标为该中心 36 人的队列内观察。
- 反例（模拟报告）　第二篇抗原论文仍引用甲中心同一批 54 份标本。声称“另一个人群已重复确认”缺乏独立来源。

## 一手出处

[STROBE 原作者发布的队列与横断面研究清单](https://www.strobe-statement.org/checklists/)，第 5、6、13、14、21 项涉及场景、参与者、特征与可推广性。
