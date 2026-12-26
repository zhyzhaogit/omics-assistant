---
name: assay-table-record-audit
description: 审阅历史检测汇总表的记录编号、空缺、重复和来源映射。Assay table record IDs and missing entries.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 只读历史汇总表、编号字典、来源登记簿及缺失码说明，离线检查记录元数据
aliases: 实验记录,历史实验表,检测汇总表,检测记录,记录编号,缺失码,编号重复,来源登记簿,表格审计,assay records,assay table,missing IDs,record ledger,duplicate identifiers
---
# 历史实验记录审阅

只处理既有汇总表的记录元数据。保留文件版本、表名、原始行号、原始编号和来源键。以只读形式生成差异清单，所有更正建议指向原行。

## 三本账的核对

1. **登记清单**　确认编号唯一的范围。若不同批次可以使用同号，按登记规范使用批次与编号的组合键。编号按文本保留前导零。另列去空白后才发生的碰撞。
2. **实际记录**　统计总行数、空键行数、有效唯一键数、重复多出的行数。对非空键应满足“行数 = 唯一键数 + 重复多出的行数”。同号不同来源的冲突单列。
3. **来源关系**　将实际键和应有键双向比较，分别报告漏记和清单外记录。缺号须由登记簿证明。将空白、未知、不适用、明确记录的零按字典区分。缺失计数写明适用记录总数。

## 交付与停止

交付逐行问题表和按异常类型的汇总，指出同一行可同时有多个问题。缺编号规则时暂停自动合并，缺登记簿时只报可见重复与空值，停止推断应有记录数。

## 核验示例

- 正例（模拟登记）　应有 01、02、03，实见 01、02、02、03。4 行、3 个唯一键、1 条多余重复、0 个漏号，账目闭合。
- 反例（模拟登记）　应有 01、02、03，实见 01、01、03。仅凭行数相等判齐全会漏掉缺失的 02 和重复的 01。

## 一手出处

[W3C Metadata Vocabulary for Tabular Data](https://www.w3.org/TR/tabular-metadata/) 的 primaryKey、foreignKeys、null 和 required 属性提供表格记录约束的正式定义。
