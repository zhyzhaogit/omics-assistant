---
name: survival-analysis-clinical
description: 右删失生存分析、风险集与中位生存期。Audit Kaplan–Meier survival curves and censoring by group.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: analysis
requirements: 患者标识、组别、随访时间及已确认的事件编码
aliases: 生存分析,生存曲线,中位生存期,风险集,在险人数,删失,随访,Kaplan-Meier,KM curve,median survival,at risk,censoring,log-rank,Cox,总生存期,随访时间,overall survival,death events,censored,censoring time,Kaplan Meier
---
# 分组生存分析

推荐输入 `cohort.csv(patient,group,time_months,event)`，一人一行。核实唯一患者 ID、非空组别、共同起点、终点定义、时间单位和编码（1 事件，0 右删失）。时间须有限且非负。遇重复、缺失、编码不明先列问题行并停止。下述算法假定从起点进入观察且组内删失独立。延迟入组、区间删失或竞争风险累计发生率需另行确定方法。

## Kaplan–Meier 复算

按组从 S=1 开始。每个不同观察时间 t 记录一行，含仅删失的时间。风险集 n 为时间 ≥ t 的人数，d 为当时事件数，c 为当时删失数。同一时点先计事件，再移除删失。更新 S ← S × (1−d/n)，下一行风险集为 n−d−c。核对各组事件与删失之和等于人数，生存率单调不增。并列和中位数核验见 [风险表核验](references/risk-table.md)。

- 输出 `km_risk.csv(group,time_months,at_risk,events,censored,survival)`，survival 写更新后的概率。用此表核对阶梯曲线和删失标记。
- 输出 `km_median_survival.csv(group,median_survival_months)`。中位数取未舍入 S 首次 ≤ 0.5 的时间。未达到时保留组别，数值留空，正文标注“未达到”。全删失组同样处理。
- 记录实际 Python/lifelines 或 R/survival 等版本及区间算法。需要组间检验时注明 log-rank 为未校正比较，无事件则停止检验。另拟合 Cox 模型需明确参照、协变量、有效事件数、比例风险诊断和收敛情况。报告 HR 及置信区间，区分调整前后结果。

复算例：同组 (月,事件) 为 (2,1)、(2,0)、(5,1)，风险集为 3、1，生存率为 2/3、0，中位数为 5 月。若末例改为删失，中位数未达到。

方法依据：[Kaplan 与 Meier，1958](https://doi.org/10.1080/01621459.1958.10501452)。
