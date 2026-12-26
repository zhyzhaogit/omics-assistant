---
name: genetic-constraint-gating
description: 审查 gnomAD 遗传约束汇总中的覆盖、零计数和上界。Constraint metrics, observed/expected and LOEUF.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 版本化约束表、覆盖与质量标记、注释版本及指标词典，离线表格环境
aliases: 基因约束,遗传约束,观察期望比,缺失与零,覆盖不足,gnomAD,LOEUF,pLI,constraint metrics,observed expected,zero counts
---
# 遗传约束指标审查

记录 gnomAD 发布批次、组装、转录本及版本、变异类别、覆盖范围和原始质量标记。同名基因多条转录本分别列出，沿用来源声明的代表转录本。比较两个批次时先交代样本量、参考和指标定义差异。

## 先区分未评估与观察值为零

将每行归入缺必要字段、覆盖未达来源要求、期望值不可用或可评估。另存所有异常标记以免掩盖重叠问题。只在同口径且期望值为正的可评估行重算观察数除以期望数。报告有效行里观察数为零的数量。LOEUF 是相应功能缺失观察期望比的置信上界，直接核对发布值和区间说明。

交付各状态计数、分母及原值对照。期望为零时比值留空，缺覆盖说明时停止跨组解释。旧版本分界值需按原文标注适用批次，避免直接移用于另一版。

## 核验示例

- 正例　覆盖合格，甲观察 0、期望 8，乙观察缺失、期望 8。有效 1 行，零观察 1 行，缺失 1 行。甲的点估计为 0。
- 反例　由观察数 0 推出 LOEUF 等于 0。缺置信区间时无法从这个点估计读出上界。

依据　[gnomAD 团队关于版本、参考组装和约束指标的说明](https://gnomad.broadinstitute.org/news/2024-03-gnomad-v4-0-gene-constraint/)
