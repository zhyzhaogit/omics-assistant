---
name: consensus-disease-signature
description: 跨队列表达结果的独立性、共识与异质性。Cross-cohort expression signature consistency.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: analysis
requirements: 各队列匿名效应汇总表、标准误、比较定义与重叠记录，使用 Python/NumPy
aliases: 跨队列一致性,疾病表达特征,共识特征,异质性,独立队列,队列重叠,consensus signature,disease signature,cross-cohort,heterogeneity,replication,病例对照,效应大小,between-study variation,expression estimates
---
# 跨队列表达结果的一致性

先建“论文—数据集—受试者来源”对应表，核对重发数据、共享对照及入组时间。对同一匿名特征，记录每队列的结局、比较方向、测量尺度、调整变量、估计值 y 与标准误 s。仅有显著条目时，标出选择性报告，未列出的结果记作未知。

## 区分方向支持与幅度差异

- 将可比结果统一为病例相对参照的方向。按预先约定的来源优先级每个独立队列保留一个估计，保留选择依据。重叠无法消解时并列展示，暂停独立合并。列出每项可评估队列数、正向、负向、零值与未覆盖数。
- 对相同尺度、相同估计目标、有限且 s>0 的独立估计，用 w=1/s² 和加权中心 m=Σ(wy)/Σw 计算 Q=Σ[w(y−m)²]。k≥2 时 I²=100%×max(0,1−(k−1)/Q)，Q=0 记 0%。小 k 下不确定性大。缺少标准误时限于方向和范围。
- 交付逐项证据矩阵、异质性表及每次去掉一队列后的方向变化。明确共识判据和覆盖门槛，避免凭多数符号宣称普遍适用。

正例：三个独立估计为 1、2、3，标准误均为 0.5。方向支持 3/3，加权中心 2，Q=8，I²=75%。

反例：第三份结果来自第一队列的重复分析，无法再记三次独立支持。若按原定规则保留前两份，独立数为 2。

出处：[Cochrane Handbook 第 10 章，逆方差和异质性](https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-10)。
