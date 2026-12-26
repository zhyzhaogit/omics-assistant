---
name: tissue-coverage-comparison
description: 比较组织表达汇总的样本覆盖与来源差异。Tissue coverage, HPA and GTEx expression summaries.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 已发布的分组织汇总表、组织词典和样本分母，离线表格环境
aliases: 组织表达,组织覆盖,样本覆盖率,组织亚区,供体数,表达图谱,组织对照,HPA,GTEx,tissue atlas,donor coverage,subtissue,nTPM
---
# 组织表达证据对照

先为两份资料各列一行版本卡，写出发布批次、物种、注释版本、测量层次、单位、汇总函数与分母来源。核对标识是否指同一统计对象。区分供体、标本和有有效数值的标本。只有样本总量时，供体覆盖率留空。

## 一张组织表达表究竟覆盖了谁

保留原组织名和层级映射。仅在定义相同的组织交集上比较，另列两侧独有项。覆盖率用有效标本数除以该组织应有标本数，零表达仍算有效，未测单列。汇总多组织时分别给出样本加权比例与组织等权平均。若标本可能跨组重复，注明分母是标本记录数。

交付组织对照表、分母说明和冲突表。检查共识数据是否已经包含另一来源，避免视为独立复核。亚区最大值、整器官中位数或不同测量层次缺乏共同口径时停止数值合并，保留各自摘要。

## 核验示例

- 正例　两个互斥组织分别覆盖 9/10、1/2，记录加权覆盖为 10/12，组织等权为 70%。两种结果各有清楚分母。
- 反例　一侧只有整器官，另一侧报告三个亚区且共享供体。把三个供体计数相加用作器官独立人数会重复计数。

依据　[Human Protein Atlas 组织数据字典](https://www.proteinatlas.org/humanproteome/tissue/data) · [HPA 历史版汇总定义](https://v21.proteinatlas.org/about/download)
