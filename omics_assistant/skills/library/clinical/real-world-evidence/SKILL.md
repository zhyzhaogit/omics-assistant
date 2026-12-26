---
name: real-world-evidence
description: 审查真实世界观察队列的纳入、基线平衡与删失偏倚。Real-world evidence, propensity score balance and confounding.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: analysis
requirements: 观察队列筛选流水、分组基线和随访汇总，可读表格及基础统计环境
aliases: 真实世界证据,观察性队列,倾向评分,匹配后平衡,基线平衡,标准化差异,未测混杂,RWE,observational cohort,propensity score,SMD,confounding,登记队列,残余混杂,real-world,registry data,unmeasured confounding,加权平衡,逆概率加权,baseline balance,weighting,unmeasured confounders,claims data
---
# 真实世界队列的可比性审查

读取数据来源、纳入日期范围、资格判定时点、分组时点及随访起点。逐组核对候选人数减各步互斥排除数是否等于入组人数，再核对匹配前后人数。若分组依赖随访期间才知道的信息，标出需要先存活到分组时点的时间段，暂停因果解释。

## 检查可测差异与随访流失

对连续基线项，按报告指定的参照标准差复算标准化差异。若采用匹配前合并尺度，分母取 √[(s₁²+s₀²)/2] 并在匹配后沿用。二分类项可用两组比例差除以 √{[p₁(1−p₁)+p₀(1−p₀)]/2}，注明取值阶段。零分母时直接展示原始分布。检查分布尾部、缺失比例和共同支持范围，避免只看显著性。

按同一截止日列出结局、失访、行政删失和仍在观察的人数，按原报告互斥状态核账。对加权结果单列实际人数和有效样本量 (Σw)²/Σw²。记录组间差异性失访及未测混杂，例如资料中未覆盖的病情严重程度。

交付纳入流程、调整前后平衡表、随访去向和残余偏倚说明。缺少基线分布或时间起点时停止可比性判断，只交付已验证的计数。

正例：候选 120 人，依次排除 10、6 人，入组 104 人。两组均值差从 4 降到 1，固定标准差 10，标准化差异从 0.40 降到 0.10，支持该项差异缩小。

反例：两组均值完全相同，但一组失访 30/100，另一组 2/100，且缺少失访原因。仅凭均值一致即断言无偏，应退回。

方法依据：[Austin，2009，倾向评分匹配后的平衡诊断](https://doi.org/10.1002/sim.3697)。
