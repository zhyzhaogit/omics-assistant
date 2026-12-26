---
name: open-targets
description: 核对 Open Targets 关联证据导出的实体标识、发布版和分页完整性。Open Targets GraphQL evidence pages and release audit.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: reference
requirements: 固定查询摘要、平台发布版、分页响应与错误记录，离线 JSON 解析环境
aliases: Open Targets平台,关联证据,证据分页,疾病标识,查询快照,平台版本,Open Targets,GraphQL,evidence pages,disease ID,association export
---
# 公开证据查询

先写明发布版、响应日期、查询字段、实体类型、目标及疾病稳定 ID、筛选和排序。把返回的 ID 与请求逐项核对，保留别名映射。区别关联汇总行、原始证据行与文献数。比较总量时必须使用同一个实体对、证据来源和过滤范围。

## 判断公开关联证据是否收齐

按对应发布版的接口定义检查页序。对使用 index 和 size 的响应记录请求页、实际 rows 长度及声明总数。检查错误数组及其字段路径，成功状态码仍可能伴随局部空值。用该版本定义的记录键检查跨页重现，单凭相同文献号不能折叠两种证据。

交付逐页日志、唯一证据数、未完成字段及完整性判定。出现版本切换、断页、重复页或实体错配时冻结已核对部分，标出恢复所需的页和版本。无法确认末页时暂停全量比例。

## 核验示例

- 正例　同版同条件声明 5 行，两页各返回 3、2 条，5 个键互异且无错误。可报完整 5 条。
- 反例　页面返回成功，但第 2 页的证据字段为 null，错误路径指向该字段。只报已读页，不能填零。

依据　[Open Targets 官方接口说明](https://platform-docs.opentargets.org/data-access/graphql-api) · [平台团队分页与版本变更公告](https://community.opentargets.org/t/platform-graphql-api-changes/2143)
