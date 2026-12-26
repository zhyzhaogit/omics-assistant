---
name: flow-cytometry-analysis
description: 复核流式细胞术统计表中的父门分母、计数守恒和批次。Audit flow cytometry gate counts and percent of parent.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 既有门层级汇总表、分母标签、互斥关系、样本和批次说明，可离线计算
aliases: 流式细胞术,流式统计,父门,子门,门控百分比,事件数,父群比例,flow cytometry,parent gate,percent of parent,gate frequency,event counts,FlowJo
---
# 流式统计表的父子分母

仅阅读已导出的统计数字与图注。每行保留样本、批次、完整门路径、父级路径、事件数和百分比列标题。不同父级下的同名末级分开核对。先确认事件数来自同一批次、同一总体，且计数未经加权。

## 核对百分比和计数

对照父级事件数 P、子级 C、总事件数 T。检查 0≤C≤P≤T 及计数为整数。父级占比为 100C/P，总体占比为 100C/T。分母为零时对应比例留空。按原表显示精度核对舍入。逐层条件比例连乘可复核相对根节点的份额，优先采用未舍入计数。

只有子类互斥且已列全时，子类合计才应等于父级。互斥但未列全时报告剩余数；允许重叠时不能据合计推断丢失量。按批次列有效样本数与异常行数，组别和批次完全重合时暂停组别归因。交付逐行复算表和计数差异清单。缺父级路径或分母标签时停止该行百分比判定。

正例：总数 1000，父级 400，两个互斥且穷尽的子级为 120 和 280，计数守恒。首个子级占父级 30%，占总体 12%。

反例：相同计数的导出表将 12% 标作“占父门”。该列分母用错，不能据此比较父群内部构成。

依据：[ISAC，MIFlowCyt 1.0，门层级与百分比报告要求](https://isac-net.org/resource/resmgr/docs/miflowcyt1-0.pdf)。
