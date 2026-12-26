---
name: tissue-expression-specificity
description: 核对参考组织表达摘要的样本人群、组织边界和特异性声明。GTEx tissue specificity and coverage review.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: reference
requirements: 公开组织汇总表、版本与人群说明、组织清单及有效供体数，离线读表和原文
aliases: 组织特异性,组织表达谱,组织偏好,组织覆盖,低覆盖组织,组织中位数,参考人群,GTEx,tissue specificity,tissue expression,median TPM,tissue panel,donor coverage,组织亚区,合并组织,anatomical region,tissue atlas,expression atlas,pooled tissues
---
# 组织表达特异性统计

## 界定“在哪些组织中”

从原文记录参考队列、人群构成、纳入限制、数据版本和所用表达单位。把计划比较的组织清单与实际发布的组织逐一对应，注明解剖亚区、合并组织和细胞系。分别列样本数与有效供体数，核查中位数按样本还是按供体计算。同一供体提供多个部位时，跨组织样本总数不能充当独立人数。

## 复核已有特异性描述

为每个组织标记可比较、低覆盖、未测量或未超过报告限。覆盖阈值沿用原报告，未声明时给出人数并保留阈值未知。仅对同一单位、同一汇总层级的既有数值核对报告指定的比值。要求分子和分母均严格高于各自的报告限且分母非零。条件未满足或报告限未知时列原数和已知界限，暂停有限倍数判定。缺失组织保留缺失值。仅有中位数时无法推得个体分布或显著性。

交付组织覆盖矩阵、原结论适用的人群与部位、复核比值和缺失说明。组织字典或分母人群无法对齐时停止跨库比较。

**正例** 原报告要求至少 20 名有效供体。甲、乙、丙分别有 36、24、8 人，丁未测。甲乙同口径中位数为 12 和 3 TPM，均高于各自的报告限 1 TPM。可核实甲为乙的 4 倍，丙低覆盖、丁缺失，覆盖达标 2/4。

**反例** 已测两组织中一项为 0，另外八个组织未报告。把八个缺值补成零再宣称“仅在一个组织表达”，超出了该表的证据范围。

方法依据：[GTEx Consortium，2020，跨组织参考队列及样本构成](https://pmc.ncbi.nlm.nih.gov/articles/pmid/32913098/)。
