---
name: review-run-reproducibility
description: 审阅历史运行卷宗、冻结输入、环境锁和复算覆盖范围。Run dossier replay and archived input identity.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: platform
requirements: 原始卷宗、目标会话与运行标识、复算回执，离线读取归档清单或项目复算器输出
aliases: 运行卷宗,历史任务,复现记录,卷宗复算,归档输入,冻结输入,复算范围,环境锁,运行回执,任务复现,dossier replay,archived inputs,run receipt,environment lock,replay coverage,verification receipt,run dossier,reproduction evidence
---
# 本项目任务复现说明

先写下要验证的具体文件和统计量。以目标 session_id、run_id 为索引，沿卷宗里的输入引用、执行记录和产物逐段取证。同一会话内多轮运行可能产生同名文件。

## 审阅顺序

- 将输入上下文、执行回执和实际归档成员并排。按对应协议检查文件 ID、路径映射、字节数与 SHA-256。记录冻结时的引用，后来同名上传的文件不能补作历史证据。
- 对聊天卷宗，检查 chat_execution 的调用标识、顺序、执行环境与 environment_lock.json 的对应关系，保留中间失败和最终调用状态。归档代码仅作记录读取。
- 抄录复算器的 status、scope 及返回的 verified、not_checked 清单。verified 只支持指定检查项。incomplete 指证据不足，unsupported 指当前复算器缺少适用规则，failed 需追查格式、身份或数值差异。分别记录字节一致性和独立数值核对。
- 对生存汇总，区分队列基线、风险集与中位数、模型拟合。协议和聊天卷宗支持的文件范围可能不同。

## 交付与停止

交付「运行标识｜输入引用｜归档成员｜复算项｜状态｜未核范围」。缺少原始回执时仅列可见证据。出现跨运行引用或输入摘要冲突时停止数值归因，注明冲突双方。

## 核验示例

- 正例（模拟回执）　同一运行的输入和环境一致，kaplan_meier/v1 返回 verified，列出 km_risk.csv 和 km_median_survival.csv。可报告这两张表通过。
- 反例（模拟回执）　回执仅验证 cohort_baseline_summary.csv，摘要却称回归系数已复现。模型拟合缺少复算证据。

## 一手出处

本仓库 scripts.replay_dossier 的 _input、_replay_chat、replay_dossier 与 tests/test_dossier_replay.py。溯源概念见 [W3C PROV-DM，实体、活动与派生关系](https://www.w3.org/TR/prov-dm/)。
