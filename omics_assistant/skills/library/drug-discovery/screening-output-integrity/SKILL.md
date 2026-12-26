---
name: screening-output-integrity
description: 对账既有筛选结果的分块、重复与缺行。Screening output integrity, shard reconciliation and weighted totals.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 批次清单、预期记录键、分块统计与全表，离线 CSV 和文件摘要工具
aliases: 筛选结果,分块汇总,分片合并,结果对账,漏行,重复项,批次完整性,screening results,screening shards,shard audit,missing rows,batch reconciliation,duplicate IDs,分批均值,整表汇总,加权均值,分批结果,合并均值,合并对账,weighted mean,shard reconciliation
---
# 筛选结果统计复核

以冻结批次清单为基准，核对批次号、分块号、文件摘要、预期行数和唯一键定义。合法重复测量须有独立记录号。把输入键清单与输出键做双向差集，分别报告缺失、额外、块内重号、跨块重号。重传文件在摘要一致时只记一份。

## 分块交付能否还原整张结果表

明确每个块的成功、失败和未处理是否互斥穷尽。仅对互斥的块相加计数。总体均值用各块有效数乘块均值之和除以总有效数，核对全表重算值并记录舍入误差。分位数需从全表复核，块中位数无法还原总体中位数。

交付按块差异表、异常键清单与全表汇总。无预期键清单时只能说明内部一致性。冲突重号未裁定、有效数缺失或分母为零时暂停合并相应统计量。

## 核验示例

- 正例　两块有效数 2 和 8，均值 10 和 5，键互斥且齐全。全表均值应为 6，若交付表为 6 则一致。
- 反例　清单含 A、B、C、D，交付 A、B、B、D。虽然行数同为 4，仍缺 C 且 B 重复。

依据　[W3C 表格主键与行验证](https://www.w3.org/TR/tabular-data-model/) · [RFC 8493 文件清单与完整性核验](https://www.rfc-editor.org/rfc/rfc8493)（分块算术另按上述定义复核）
