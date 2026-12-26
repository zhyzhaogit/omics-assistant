---
name: disease-progression-longitudinal
description: 核验病程随访的访视顺序、配对变化和重复测量缺失。Longitudinal disease progression, repeated measures and dropout.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: analysis
requirements: 去标识的访视序列计数、各时点及配对汇总、量表字典，现有表格计算环境
aliases: 纵向病程,随访变化,访视顺序,重复测量,失访,配对变化,病程轨迹,longitudinal,visits,paired change,dropout,repeated measures,复诊,随访评分,访视缺失,随访配对,paired follow-up,follow-up counts,paired observations,change from baseline
---
# 病程随访中的人数、访视与变化量

从已有汇总中取访视代码与实际时间的对应表、每种访视序列覆盖的独立人数、各时间窗应访与实访数、评分方向和单位。序列表的每人只能归入一种完整模式。用研究给定的起点及时间窗排序，核实标为基线的记录是否早于随访，单列重复登记和计划外复诊。

## 还原随访分母

按模式人数求和得到独立个体数，再按各列是否到访加总，交叉核对访视表。同一窗内多次登记需要已确定的归并规则。中间缺一次后回访属于间歇缺失，末次有记录后持续缺访才可能失访。尚未到期的人从该窗应访分母中扣除。

分别报告各时点观察均值、同一批人的配对平均变化。配对变化的标准误需要变化量标准差与配对人数，两个时点各自的标准差无法给出配对协方差。审阅已有趋势模型时记录个体内相关处理、时间刻度和缺失假设。若失访与病情有关，注明完整随访者可能存在选择偏倚。

交付访视核对表、缺失模式表及变化量摘要。若仅有各时点人数，停止推算独立总人数和配对变化，索取交叉随访计数。

正例：基线、月一、月二三次都到者 6 人，仅到基线者 2 人，基线与月二到者 2 人。独立人数 10，实访为 10、6、8，合计 24 人次。月二配对者基线均值 12、月二均值 9，平均变化为 −3。

反例：基线 10 人均值 12，末次 6 人均值 9，缺少这 6 人的基线均值。将 −3 写成个人平均变化应判为证据不足。

方法依据：[Liang 与 Zeger，1986，纵向数据中的个体内相关](https://doi.org/10.1093/biomet/73.1.13)。
