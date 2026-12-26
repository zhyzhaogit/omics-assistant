---
name: clinical-variant-allelic-series
description: 核对人类变异系列的 ClinVar 编号、疾病条件与分类分歧。Allelic series, ClinVar submissions and review status.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 公开变异汇总表、ClinVar 发布日期、参考版本和疾病标识，离线可读
aliases: 人类变异,等位变异系列,变异分类,变异解读冲突,提交记录,星级,ClinVar,VCV,RCV,SCV,allelic series,conflicting classifications
---
# 人类变异证据汇总

固定数据库发布日期、参考组装和转录本版本，保留原始标识及版本后缀。先核对记录描述的对象是单一等位变异、组合还是单倍型。同一整数可能属于 Allele ID 或 Variation ID，连接时保留命名空间。

## 把变异、疾病和提交记录分开计数

按 VCV 查看变异或变异组合，按 RCV 对照变异与疾病，按 SCV 核对提交者及历次更新。对同一提交保留截止日有效版本，历史版本单列。分开整理胚系分类、体细胞临床意义与致癌性。只在疾病、分类体系及解释对象一致时标注分歧，保留审查状态、评价日期和原文。星级说明审查情况，不能代替分类本身。

交付版本化交叉表、提交数和分歧清单。参考版本或疾病映射缺失时暂停归并。组合记录缺少单独解释时保留组合层级，结论限于公开证据描述。

## 核验示例

- 正例　同一 RCV 下，提交甲有第 1、2 版，乙有第 1 版。截止日三版均已发布，当前对照取甲 2 和乙 1，共两份提交。
- 反例　把同一 VCV 下两个不同疾病的分类差异直接记作同病冲突。需回到疾病层重新分组。

依据　[ClinVar 标识与版本说明](https://www.ncbi.nlm.nih.gov/clinvar/docs/identifiers/) · [审查状态定义](https://www.ncbi.nlm.nih.gov/clinvar/docs/review_status/)
