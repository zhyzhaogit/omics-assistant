---
name: chip-atlas-diff-analysis
description: 核对 ChIP-Atlas 差异峰或差异甲基化区域报告的组别方向与数据覆盖。Audit Diff Analysis contrasts and differential peaks.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: reference
requirements: 公开比较结果的图例、组别来源、参考组装及纳入计数，离线审查
aliases: 差异峰,组间对照,差异区域,差异甲基化区域,差异峰方向,ChIP-Atlas Diff,Diff Analysis,differential peaks,differential regions,DMR,contrast direction,experiment coverage,染色质差异,染色质比较,染色质开放,峰区域对照,chromatin comparison,chromatin peaks,differential chromatin
---
# ChIP-Atlas 公开组间比较的方向与覆盖

保留报告地址或论文图号、生成日期、物种与参考组装、资料类型、A/B 标签和原文对正值的定义。把两组公开记录的申报数、去重数、实际纳入数与排除原因并排。若同一来源跨组出现，单列重叠数。实验记录与独立研究数分别报告。

## 对照图表与正文

先确认表中计量的是区域数、信号比值还是甲基化比例差。对已报告的 A−B 比例差，以百分点陈述；对 log₂(A/B) 依照符号核对哪组更高。给方向计数时，把正、负、零及方向未知之和与同一筛选口径下的总数对账。把仅一组有覆盖的区域单列，避免把另一组缺值当成观察到的零。

输出组别覆盖表和逐句方向核对表，注明分母、参考版本、单位和原文定位。参考组装不同、组名被截断或正负号定义缺失时，暂停跨表方向汇总。若来源项目与分组重合，明确观察差异无法单独归因于组别。

正例：同版报告定义差值为 A−B，A 为 36%，B 为 29%，表中 +7 个百分点与正文“A 较高”一致。两组分别纳入 8/10、6/8 条，覆盖率为 80%、75%。

反例：图例明确正数表示 B 高于 A。正文把 12 条正向区域都写成 A 较高，方向应判反转，即使总条数一致。

依据：[ChIP-Atlas 官方 Diff Analysis，组别与参考组装字段](https://chip-atlas.org/diff_analysis)。
