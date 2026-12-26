---
name: multi-omics-integration
description: 跨组学样本映射、交集和缺失模态审计。Multi-omics sample alignment and modality coverage.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: analysis
requirements: 多张去标识汇总表、样本映射与访视定义，使用 Python/pandas
aliases: 多组学整合,样本交集,样本对齐,缺失模态,跨表匹配,重复键,multi-omics,sample alignment,matched samples,missing modalities,sample overlap,data layers,omics layers,visit alignment,多模态对齐,多组学缺失,missing a modality,missing modality,modality coverage,omics integration,RNA and protein
---
# 多组学样本对齐与覆盖

从已生成的汇总表和映射字典确定分析单位。区分受试者、访视、样本及模态内编号。保留原字符串、前导零和来源列。若问题要求同一份样本，匹配到同一人仍需核对样本层级。

## 先核对键，再合并数字

1. 对每个模态建立原 ID 到共同键的映射，例如受试者和访视组成的复合键。列出空键、重复键和映射冲突。空键先隔离，避免连接时互相匹配。多行对应一键时须有已确认的汇总规则，否则停止该连接。
2. 做全外连接产生键 × 模态的存在矩阵，区分整层缺失、整行缺失与个别数值缺失。报告各模态唯一键数、两两交集、全交集及并集。没有总名册时，并集无法揭示所有模态均缺的人。
3. 在约定交集上按键一对一重排，用访视和来源字段交叉核对。打乱任意输入表后重做，按共同键排序的值应完全一致。交付对齐表、覆盖模式频数、冲突清单与各组纳入比例。交集为空时停止联合统计。

正例：同访视下三表依次为 AB、CB、BAC，并集 ABC，全交集仅 B。第二表数值按 CB 为 (7,9)，B 对应 9。

反例：第二表改成 CBB 且两条 B 数值不同，直接连接会产生两行 B。暂停合并，核对访视或重复来源。

出处：[pandas.merge · 空键、indicator 与 validate](https://pandas.pydata.org/docs/reference/api/pandas.merge.html)。
