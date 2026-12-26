---
name: scrnaseq-scanpy-core-analysis
description: 单细胞质控、供体计数和伪批量复核。Audit single-cell QC and donor-level pseudobulk summaries.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: analysis
requirements: 细胞计数或质控表、过滤条件及供体分组注释
aliases: 单细胞质控,供体统计,细胞过滤,伪重复,伪批量,线粒体比例,双细胞,single-cell QC,scRNA-seq,Scanpy,donor counts,pseudobulk,cell filtering,doublet,单细胞质量,细胞质量,Scanpy QC,Python single-cell,single cell gene count,cell quality,low-quality cells,QC metrics
---
# 单细胞质控与供体统计

使用已有细胞 × 基因原始计数及按唯一细胞 ID 对齐的注释，确认计数层、物种、线粒体基因掩码、供体和分组来源。若只有汇总质控表，限于已有指标的筛选和计数。缺少供体 ID 时只报告细胞描述。缺失线粒体标记或双细胞标记时，相应指标记为未知。

## 过滤与汇总

- 逐细胞计算总计数、非零基因数及线粒体计数占比（百分数）。总计数为零时比例无定义，单列排除。Scanpy 可用 `calculate_qc_metrics` 指定计数层和已核对的 qc_vars。记录实际 Python、Scanpy 版本或实际使用的表格工具。
- 先按样本查看分布。按已确认的检出下限、线粒体上限和已有 doublet 标记过滤，写清单位与等号归属。保存逐细胞通过标志与多项原因，合计剔除数按细胞去重。按组和供体列过滤前后细胞数、唯一供体数和全部被滤掉的供体。
- 先核对独立组内每个供体的条件一致性。重复测量需保留配对键。有细胞类型时分层，按供体和条件对原始计数求和形成 pseudobulk，核对列和。PCA 图注明变换及批次。细胞不能充当独立供体重复。任一独立组少于两名有效供体时停止组间推断，其余情况仍需审查设计和自由度。

复算例：甲组供体 a 有两枚合格细胞，b 的唯一细胞标为双细胞；乙组 c、d 各一枚合格。去除双细胞后，细胞 5→4，供体 4→3，甲乙组各剩 1、2 名供体，仅作描述。

方法依据：[Scanpy 质控指标](https://scanpy.readthedocs.io/en/stable/generated/scanpy.pp.calculate_qc_metrics.html)与[Squair 等，2021](https://doi.org/10.1038/s41467-021-25960-2)。
