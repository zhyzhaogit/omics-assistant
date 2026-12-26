---
name: single-cell-annotation-review
description: 单细胞既有注释、来源和未定标签审阅。Single-cell annotation evidence and label uncertainty.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 已有簇级标签、来源与置信度记录及论文依据，使用表格审阅或 Python/pandas
aliases: 单细胞注释,细胞类型标签,注释冲突,未定类别,参考图谱,注释置信度,cell type annotation,single-cell labels,reference atlas,unassigned cells,annotation confidence,注释覆盖率,未注释簇,annotation coverage,未分类,标签映射,图谱映射,atlas assignment,unclassified,cell labels
---
# 单细胞既有标签的证据复核

审阅现成的簇级注释记录和论文证据。逐项保留数据版本、簇键、细胞数、原始标签、注释来源、参考版本、原始分数及其方向、作者阈值和证据定位。先核对两份记录是否使用同一批簇。重分群后缺少对应关系时停止逐簇一致率计算。

## 证据判定与分母

1. 对照作者的层级字典与原文图表，将有明确依据的同义词映射到共同层级，保留映射前后名称。父类与子类只在共同层级给出一致结论。粒度无法对齐时标为不可比较。共用同一参考的多个结果注明依赖。
2. 区分明确一致、同层冲突、来源不足、作者未定及未提供记录。分数只按原方法定义解释，禁止跨工具直接比较置信度或凭最高分覆盖冲突。缺少阈值时照录分数，保留不确定状态。
3. 交付逐簇审阅表，附原始置信度、冲突双方、引用位置和待核问题。按全部符合条件的簇计算覆盖率，在双方均有可比标签的簇内计算一致率。若有互斥簇的细胞数，再列细胞加权结果。无独立真值时只称一致率。

正例：三个簇含 60、30、10 个细胞，依次为双方一致、同层冲突、双方未定。可比簇覆盖 2/3，可比簇一致 1/2，按可比细胞加权一致 60/90。

反例：删掉未定簇，并以工具甲的 0.9 高于工具乙的 0.7 为由消除第二簇冲突，不能据此宣称全部一致。

出处：[Abdelaal 等，2019，自动注释比较与未分类比例](https://pubmed.ncbi.nlm.nih.gov/31500660/)。
