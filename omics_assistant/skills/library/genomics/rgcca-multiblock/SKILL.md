---
name: rgcca-multiblock
description: 复核多块典型相关的样本对齐、成分维度与跨折泄漏。RGCCA multiblock correlation and cross-validation audit.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: analysis
requirements: 各块维度和行序核对摘要、连接矩阵说明、分折与预处理记录，可离线读表
aliases: 多块模型,多块验证,分块权重,block weights,blocks,weight dimensions,component scores,多块典型相关,多表整合,数据块,行序,样本错位,跨折泄漏,多块成分,RGCCA,SGCCA,multiblock,block scores,fold leakage,canonical correlation
---
# 多数据块相关分析

## 先核对同一行代表谁

从现成报告抄录每块的观测单位、行数 n、变量数 p、保留成分数 k 和行键摘要。明确行键是否含访视号，分别比对去重键集合及**保序**键摘要。两项摘要需使用相同的编码和排序约定。若报告采用共同样本，逐块核对原行数减去未配对行数是否等于共同 n，保留各块自己的 p。

## 维度和验证证据

- 对 J 个块核查连接矩阵是否为 J×J、对称且顺序与块名一致。第 j 块得分表应为 n×kⱼ，权重表为 pⱼ×kⱼ。核对所报相关对应的块对及成分编号，标注符号约定。单侧成分换号即可改变相关符号。
- 对监督结果分开列出响应块、内层调参指标和外层留出成绩。逐外折核对训练与留出受试者交集为零，包括重复访视；查标准化、缺失填补和变量筛选的拟合范围。仅有全样本相关时，限定为样本内描述。

交付块维度核对表、每折重叠数和可采信的指标。缺保序凭据时标记行对应待核实；发现跨折复用时停止解释泛化表现。

**正例** 两块分别为 40×12、40×8，行键顺序摘要相同，各留 2 个成分。两张得分表均为 40×2，权重表分别为 12×2、8×2。外折 32 名训练、8 名留出，交集为零，预处理仅用训练集，所列检查通过。

**反例** 两块各 40 行，第二块的前两行互换，集合摘要仍相同。保序摘要不同，已有成分相关暂不可解释。

方法依据：[RGCCA 团队的块与连接矩阵定义](https://rgcca-factory.github.io/RGCCA/reference/rgcca.html)及[监督交叉验证说明](https://rgcca-factory.github.io/RGCCA/reference/rgcca_cv.html)。
