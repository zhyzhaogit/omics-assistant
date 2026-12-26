---
name: chip-atlas-target-genes
description: 核验 ChIP-Atlas Target Genes 公开注释记录的映射覆盖和缺失率。Audit TSS annotation mapping and unmapped records.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: reference
requirements: 已发布注释表的汇总计数、注释版本、距离口径和原始记录总数，离线核对
aliases: 靶基因注释,注释映射,转录起始位点,邻近注释,注释缺失率,一对多映射,Target Genes,TSS annotation,proximity annotation,gene mapping,unmapped records,annotation release
---
# 公开邻近注释的记录映射核验

核对 ChIP-Atlas 导出日期、物种、参考组装、注释库名称和发布版本，以及报告注明的转录起始位点距离口径。分别登记来源记录、注释行和去重后的标识数。引用页面日期只能说明访问时间，不能补全缺失的注释版本。

## 用来源记录作分母

仅核对已有映射统计。把 N 个唯一来源记录分为唯一映射 U、多重映射 M、确认未匹配 Z、状态未知 X。先核对 U+M+Z+X=N。报告已知命中占比 (U+M)/N、确认缺失占比 Z/N，另列 X/N。若 X 大于零，最终缺失比例只能给出 Z/N 至 (Z+X)/N 的范围。注释行数可能因同一来源对应多个条目而扩大。

交付版本对照表、四类计数与上下界。原始分母缺失或为零时停止比例计算。跨版本或距离口径不同的报告分开展示。邻近注释只能证明记录被归入该类，功能结论需另有论文证据。

正例：100 条来源中 70 条唯一对应、20 条多重对应、8 条未匹配、2 条状态未知。已知命中占 90%，最终缺失率在 8% 至 10% 之间。

反例：80 条来源展开成 96 行注释，报告以 96/80 得到 120% 覆盖率。两端计数单位不同，退回索取按来源去重的映射统计。

依据：[ChIP-Atlas 官方 Target Genes，参考组装与距离口径](https://chip-atlas.org/target_genes)。
