---
name: cell-cell-communication
description: 审查细胞间通讯报告的供体覆盖、分组与证据层级。Review cell–cell communication scores and donor support.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 匿名供体分组计数、既有通讯评分汇总及论文图注，离线核读
aliases: 细胞通讯,细胞间通信,细胞互作,配体受体,供体覆盖,通讯评分,cell communication,cell-cell interaction,ligand receptor,donor support,CellChat,CellPhoneDB,LIANA
---
# 细胞间通讯报告能支持哪一级结论

从论文或汇总表抄录图号、分组、方向标签、统计量定义、数据资源和方法版本。用已公布的匿名计数核对每组总供体数、两类细胞均有记录的供体数、得到可评评分的供体数。每层分母应逐步缩小或保持相等。分别列出缺测、未达作者纳入条件、观察值为零三类情况。

## 分清重复和证据

若同一供体出现在两个时间点，核对作者给出的配对人数。多次抽样或多个细胞群可增加记录数，独立人数按供体计。只有分组总数时无法推出具体配对数。检查评分越大是否代表更强关联，及各组是否使用相同资源与尺度。资源覆盖不同会改变报告条数，条数之比不能直接解释成强度之比。

交付逐图证据表，列可评比例、比较单位、作者主张和可支持表述。表达推断只支持候选关联，独立空间观察可支持共定位。仅在原文给出对应验证结果时登记实验验证，注明原文位置和验证对象。仅有合并气泡图时停止供体层面的显著性复核。

正例：甲组 8 人中 6 人可评，乙组 10 人中 5 人可评，可评率分别为 75% 和 50%。原文仅有推断分值，结论限于统计关联。

反例：同一供体 4 份切片共有 80 条显著记录，报告据此称 80 个独立样本获得功能验证。独立供体数为 1，验证依据缺失。

依据：[Dimitrov 等，2022，通讯推断方法与资源的比较](https://doi.org/10.1038/s41467-022-30755-0)。
