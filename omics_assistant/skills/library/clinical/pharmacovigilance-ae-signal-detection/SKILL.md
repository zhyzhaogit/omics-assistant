---
name: pharmacovigilance-ae-signal-detection
description: 复核药物警戒自发报告的去重与不成比例信号。Spontaneous adverse event reports, disproportionality and PRR.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: analysis
requirements: 病例版本去重摘要、事件词表及互斥四格计数，支持对数运算的统计环境
aliases: 自发报告,药物警戒,不良事件报告,重复上报,报告比例比,不成比例,药物安全信号,PRR,pharmacovigilance,spontaneous reports,disproportionality,adverse event,case deduplication,follow-up reports
---
# 自发不良事件报告的比例信号

取得数据截点、覆盖地区、事件编码版本、报告角色定义和病例更新规则。检查原始报告数、撤回数、合并的随访版本数及剩余唯一病例数是否衔接。一个病例多次提及同一事件只记一次。若同一病例可能同时进入关注组和参照组，先核对互斥分组结果。

## 从报告计数复核 PRR

把关注组中有、无该事件的病例记为 a、b，其他报告中对应计数为 c、d。四格之和应等于该分析范围内的唯一病例数。复算 PRR=[a/(a+b)]/[c/(c+d)]。在独立且计数充足、各格为正时，对数标准误为 √[1/a−1/(a+b)+1/c−1/(c+d)]。将 ln(PRR)±1.96 倍标准误取指数，得到近似 95% 区间。

分别记录时间段、报告来源构成及集中报道可能造成的偏差。分母是收到的报告，无法据此估计使用者中的发生率或认定因果。批量查看多种事件时保留检查总数和预设判据。

交付去重流水、四格表、比例区间和证据局限。若只有事件提及次数，停止病例级计算。零格或极稀疏时保留原计数，暂停常规对数区间，注明需核实稀疏数据方法。

正例：去重后四格依次为 20、80、20、180，共 300 例报告。报告占比分别为 20% 与 10%，PRR=2.00，近似区间 1.13 至 3.54。

反例：同一病例初报及两次更新占三行，去重摘要只列该病例。把这三行算成三例并声称风险增加三倍，计数和解释均不成立。

方法依据：[Evans、Waller 与 Davis，2001，自发报告的比例比](https://doi.org/10.1002/pds.677)。
