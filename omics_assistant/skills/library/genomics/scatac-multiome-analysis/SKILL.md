---
name: scatac-multiome-analysis
description: 核对同细胞 RNA 与染色质可及性汇总的交集、单侧丢失和供体覆盖。Paired scATAC and RNA multiome overlap.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: analysis
requirements: 分文库和供体的两模态保留数、已匹配交集及键冲突统计，离线读表
aliases: RNA and ATAC,paired nuclei,ATAC filters,同核配对,多模态配对,同一细胞,双模态,染色质可及性,细胞交集,条码重名,单侧丢失,供体掉队,scATAC,ATAC-seq,multiome,paired barcodes,modality overlap,unmatched nuclei,条码对齐,可及性矩阵,single-cell accessibility,matching barcodes,accessibility tables,accessibility matrix,ATAC and RNA
---
# 单细胞多模态统计

## 配对口径

先确认报告中的 RNA 与 ATAC 源于同一批可配对的细胞或细胞核，并记录统计阶段。核对现成匹配报告是否按文库和条码共同去重，列出一对多、跨文库重名、供体标注冲突及未知供体数。独立来源的两个队列只比较覆盖范围。

## 双向损失

在每个互斥分层记 RNA 数为 R，可及性数为 A，交集为 I。要求三者为非负整数且 I ≤ min(R,A)。仅 RNA 为 R−I，仅 ATAC 为 A−I，并集为 R+A−I。分别报告以 R、A 为起点的未配对率和 I/并集，分母为零时保留缺失。全局比例用合计数重算。另列任一单侧有记录但交集为零的供体，检查配对后组别覆盖。

交付按供体的交并表、两侧损失率和冲突清单。只有边际总数时停止计算真实交集；若配对依赖未区分文库的重复条码，暂缓所有配对结论。

**正例** 同一文库中 R=100、A=80、I=60。仅 RNA 40，仅 ATAC 20，并集 120，两侧未配对率为 40% 和 25%，交并比 50%。

**反例** 供体甲 R=30、A=25，报告匹配 28。交集超过 ATAC 总数，至少有计数单位或匹配关系错误，不能将负的单侧损失修成零。

方法依据：[Signac 团队的同细胞双模态数据与跨样本条码说明](https://stuartlab.org/signac2/articles/pbmc_multiomic)。
