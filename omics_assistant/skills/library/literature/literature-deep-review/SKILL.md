---
name: literature-deep-review
description: 结构化文献综述，追踪筛选流程、重复队列与冲突证据。Systematic review, PRISMA flow and overlapping cohorts.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 纳排标准、检索导出、筛选记录及可定位原文，离线文本与表格环境
aliases: 结构化综述,系统综述,文献纳排,文献筛选,重复发表,队列重叠,证据冲突,PRISMA,systematic review,study selection,overlapping cohorts,conflicting evidence,共用队列,多篇报告,研究重叠,多篇论文,companion papers,duplicate publications,independent studies,cohort overlap,conflicting findings
---
# 从筛选流水到独立研究的结构化综述

固定问题、对象、比较、结局和时间范围，记录各来源检索日期、检索式与实际获得的记录数。保留文献记录、报告全文、独立研究和队列四级标识。以 DOI 及题名作者识别重复记录，再用注册号、中心、入组区间和样本构成判断多篇报告是否描述同一研究。

## 核账与证据冲突

在一条检索路径内，原始记录减重复及筛前移除数得到初筛数。初筛数减初筛排除数得到待取全文数。再减未获取数得到实评全文数。每份全文只计一个主要排除理由。附加来源单列，合流时再次查重。纳入报告数与独立研究数分别核对。

对每个结局保留原文位置、有效分母、比较方向、时间窗、效应尺度、区间和调整项。重复队列按事先约定的主要报告取值，其他报告补充缺项。并列方向相反的发现，先查参照翻转和人群差异，再比较区间与偏倚来源。避免按显著与否投票。

交付筛选流程、排除清单、报告与队列映射、逐条带页码或表号的证据矩阵及冲突说明。筛选数不守恒时停止宣称流程完整。重叠未明或估计对象不同的条目暂停合并。

正例：检出 100 条，去重 15 条，初筛排除 60 条，未获取 5 篇，实评 20 篇，排除 12 篇，纳入 8 篇。若其中两篇属于同一研究且其余独立，计 7 项研究。

反例：主文与延长随访共用注册号及同一批 80 人，综述相加为 160 人并称独立重复。应保留两条时间记录，只计一个队列。

报告依据：[Page 等，2021，PRISMA 2020 声明](https://doi.org/10.1136/bmj.n71)。
