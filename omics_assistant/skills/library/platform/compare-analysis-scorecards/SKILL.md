---
name: compare-analysis-scorecards
description: 对齐两版内部评测评分卡，定位任务回退、检查项变化与重试。Compare evaluation scorecards and task regressions.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: platform
requirements: 两份内部 JSON 评分卡、任务与检查项定义、版本说明和可用的逐次记录，离线比对
aliases: 评分卡对比,两版评测,评测回退,任务对齐,对照基线,失败留存,检查项变化,重试记录,scorecard comparison,baseline scorecard,task regression,failed checks,retry history,对照评分,候选版本,新增任务,evaluation tasks,eval cards,candidate eval,baseline comparison
---
# 本项目方法比较记录

把基线和候选版本、题集修订号、评分规则、尝试次数及环境标签写在表头。先说明候选版改了什么，若模型与题目同时改变，只描述观察到的差异。

## 比较口径

1. 从 results 按 task 对齐，检查重名、改题和改判据。分出同定义的共有任务、新增、移除与定义改变四组。名称变更需要明确映射。对每项按 checks 中的 name 对比 ok，记录消失的检查项。
2. 在同定义共有任务内数出双过、双败、由败转过和由过转败。通过率变化的百分点数为 100 ×（转过数 − 转败数）/ 共有任务数。另列两版完整题集的 tasks_passed 与 tasks_total。
3. 本项目 summarize_scorecard 允许多次中任一次成功即算任务通过，results 取最佳尝试。逐次记录另列首试、重试、超时及失败证据。汇总卡的耗时和令牌数不能代替所有尝试的开销。

## 交付与停止

交付配对表、版本变更说明、失败任务与检查项原文，并注明哪些成本可比。无共有任务时停止计算配对差值。只有最佳尝试时将首试成功率标为未知。

## 核验示例

- 正例（模拟卡）　基线甲过乙败，候选甲败乙过丙过。共有任务均为 1/2，变化 0 个百分点，甲回退、乙改善、丙新增。
- 反例（模拟卡）　候选甲先失败后通过，汇总只留通过项。把它记作首试通过会漏掉一次失败。

## 一手出处

本仓库 scripts.eval_domain 的 summarize_scorecard、scripts.eval_compare 的 compare_scorecards 与 tests/test_eval_compare_and_cases.py。
