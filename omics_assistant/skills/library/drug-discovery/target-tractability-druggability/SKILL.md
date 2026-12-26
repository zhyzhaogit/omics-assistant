---
name: target-tractability-druggability
description: 盘点可研究性与成药性标签的来源等级、时间和冲突。Tractability and druggability evidence provenance.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: reference
requirements: 带日期的公开证据条目、分级字典、历史版本和引文，离线文献表
aliases: 可研究性,成药性,证据分级,来源等级,历史标注,可成药性,tractability,druggability,clinical precedent,evidence buckets,conflicting annotations
---
# 可研究性证据盘点

限定在已发布标签及其引文。按稳定编号、发布批次、类别和判据版本建立台账。分列原始资料日期、数据库收录日期、审查截止日。保留原始分类及其定义，逐条找出支持该标签的原文位置。

## 核对可研究性标签的依据

另设来源层次，区分可定位的一手研究、带引文的整理记录和仅有计算标记的条目。来源层次只表示可追溯程度。各类别的编号按本版词典解释，跨类别不取平均。多库转引同一研究只算一条独立出处。

交付来源矩阵，分开统计有支持、明确相反、未收录、缺字段和超出截止日。先检查冲突双方是否同一版本、类别和适用范围。若同口径仍相反，保留双方及原文，暂停综合判定。缺分级字典时只抄录原标签。

## 核验示例

- 正例　两条数据库记录同引文献甲，另有一项无引用的计算标签。应报告 3 条记录、1 个可追溯原始研究、1 个待核标签。
- 反例　旧版字段为空，新版注明有依据。将其称作从否定转为肯定会把旧版缺失错作反证。

依据　[Open Targets 的可研究性分类说明](https://platform-docs.opentargets.org/target/tractability)
