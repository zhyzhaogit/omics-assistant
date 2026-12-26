---
name: clinicaltrials-landscape
description: 从固定快照统计临床试验注册状态，检查漏页和重复登记。ClinicalTrials.gov registry census, NCT IDs and recruitment status.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: reference
requirements: 截至日期、检索条件、注册记录分页 JSON 和请求日志，离线可读
aliases: 临床试验全景,试验注册,招募状态,临床研究登记,登记号,分页去重,NCT,registry snapshot,recruiting,trial landscape,ClinicalTrials.gov
---
# 注册研究概览

先写明截止时间和时区、筛选条件、排序、数据更新时间与所收页数。将研究首次公开、记录最后更新、状态核实三个日期分列。要重建过去的招募状态，须有当时快照或对应历史版本。今天导出的记录即使首次公开较早，也可能已改变状态。

## 如何数清截止日的注册研究

逐页记入请求标记、返回行数、下一页标记及错误。用 NCT 加八位数字的格式检查主登记号，保留原始编号和来源页。相同主号的相同版本只计一次，别名须有官方对应记录。遇同版状态冲突，保留两行待核，研究数只计一项。按研究整体状态分组，单个中心仍在招募不能覆盖研究状态。

交付逐页对账表和按状态分层的唯一研究数，未知、冲突各占一栏。断网、游标循环或末页缺失时，写明最后成功页与缺口，只报已见下限。若接口提供同口径总数，再核对去重数。

## 核验示例

- 正例　两页分别含甲乙、乙丙，乙为相同版本，末页无后续标记，声明总数为 3。登记号去重后为 3，重复 1 行。
- 反例　第一页列出 20 项且仍有下一页标记，第二页超时。将总量写作 20 或报告全库招募比例均无法通过。

依据　[ClinicalTrials.gov 注册字段](https://www.clinicaltrials.gov/policy/protocol-definitions) · [API 迁移说明](https://www.clinicaltrials.gov/data-api/about-api/api-migration)
