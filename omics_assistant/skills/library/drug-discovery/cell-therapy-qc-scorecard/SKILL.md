---
name: cell-therapy-qc-scorecard
description: 核对已发表细胞治疗质控表的统计单位、分母与缺报。Cell therapy QC reporting, denominators and missing results.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 已发表的批次汇总、指标脚注和缺报计数，离线阅读及表格环境
aliases: 细胞治疗质控,质量报告,批次分母,质控评分表,指标缺报,可评价批次,cell therapy QC,lot summary,quality scorecard,evaluable lots,missing batches
---
# 细胞治疗质控报告的分母审查

从公开报告提取文献标识、表号、统计期间、指标原名、作者给出的定义和计数单位。区分批次、受试者与检测记录。对同一批次的多次记录，只有原文给出归并口径时才能核对批次比例。审阅范围限于报告质量和数字一致性。

## 把结果比例和资料覆盖分开

逐项记载应报告批数 N、可评价批数 E、原文归入指定类别的批数 K。检查 0≤K≤E≤N。N 为零时仅列计数，覆盖率、条件占比和全体占比上下界均留空。N 为正时，覆盖率为 E/N。若所有缺失均可归入或排除该类别，全体占比的逻辑界限为 K/N 至 (K+N−E)/N。仅 E 为正时计算可评价批次中的条件占比 K/E。

将未报告、原文注明未测、结果不可解释及不适用分别列出。确认不适用项是否已从 N 中排除。跨文献对照前，核对指标定义、统计时期、研究是否重复及批次口径。多项边际比例无法还原同时符合多项的批次数。

交付逐指标分母表和不可比较原因清单。E 为零时停止条件比例计算。缺定义时保留原表摘录，暂停跨报告合并。结论限于已发表资料的完整性，由原研究负责产品判定。

正例：应报 50 批，可评价 40 批，其中 36 批被原文归为 A 类。覆盖率 80%，条件占比 90%，全体 A 类占比范围为 72% 至 92%。

反例：甲文按 40 批计数，乙文按 40 次记录计数且含复测。直接加成 80 批并排名，应判为分母不兼容。

资料依据：[FDA，人体体细胞治疗资料指南中的批次与结果记录要求](https://www.fda.gov/media/73624/download)。
