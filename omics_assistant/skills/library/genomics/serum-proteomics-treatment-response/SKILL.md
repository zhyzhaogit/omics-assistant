---
name: serum-proteomics-treatment-response
description: 血清蛋白组随访变化与个体配对核验。Longitudinal serum proteomics and paired response.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: analysis
requirements: 去标识个体访视汇总值、基线与随访窗口及既有分组，使用 Python/pandas 与 SciPy
aliases: 血清蛋白组,纵向变化,随访缺失,个体内变化,重复测量,配对差值,serum proteomics,longitudinal response,paired change,follow-up,within-subject
---
# 血清蛋白组纵向变化复核

使用已有受试者 × 访视 × 匿名指标的汇总值。确认单位、变换、基线、目标时间窗、组别和原报告对响应的定义。核对实际时间与访视标签。多次记录落入同一窗口时先查预定选择规则，禁止按变化幅度择取。

## 配对与失访

1. 按指标分别列出基线、随访、完整配对、仅基线、仅随访和重复记录数。检查每人的组别是否一致。未提供受试者映射时只能核对各时点边际统计，暂停配对分析。
2. 对完整对计算 Δ=随访−基线。报告配对人数、平均差、中位差与离散度。若差值近似正态、个体独立且差值有变异，至少两对时可用配对 t 区间，标准误为差值样本标准差除以 √n。仅有两个时点各自的标准差无法恢复差值方差。
3. 多个时间窗逐窗标注分母，跨窗重复记录保留个体归属。组间比较直接报告两组平均变化之差。核对原报告是否处理个体内相关和多重比较。交付配对流转表与逐窗变化表，并比较失访者和完成者的基线分布。限于描述已观察到的变化。

正例：甲 2→5，乙 6→5，丙 10→缺失。完整 2 对，差值为 3 和 −1，平均变化 +1，标准误 2，失访 1 人。

反例：用随访均值 5 减全部基线均值 6 得 −1，混用了不同人群。若乙存在两个未区分的随访值，先暂停该窗口的配对汇总。

出处：[SciPy · ttest_rel 的差值方向和配对自由度](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.ttest_rel.html)。
