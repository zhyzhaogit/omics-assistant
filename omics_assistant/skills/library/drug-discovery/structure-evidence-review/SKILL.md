---
name: structure-evidence-review
description: 核查结构论文中的档案标识、修订记录和观察依据。PDB entry revisions, experimental evidence and computed models.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 论文图表、公开条目元数据、修订历史及证据类型说明，离线可读
aliases: 结构证据,实验结构,结构条目,结构论文,结构版本,实测与预测,PDB entry,experimental structure,computed model,revision history,structure archive
---
# 结构研究记录复核

逐图登记文献号、图号、档案库、条目 ID、公开日、修订版、实体号和作者声明的方法。确认引文指向条目、实体还是组装体，链标签注明作者编号或档案编号。对作废和替代关系保存原号与替代号，追查论文发表时实际可用的版本。

## 图注所说的结构来自哪一版记录

把原始观察资料、基于观测解释的结构模型、计算预测及论文示意图分列。对混合来源的图逐部分核读图例和条目方法字段。记录作者给出的全局质量指标及适用范围，局部陈述需要对应的局部证据说明。重复引用同一档案仅计一个条目。

交付图号与档案版本对照、支持范围及修订差异。标识无法唯一解析、方法冲突或缺历史快照时暂停观察性结论，明确指出待查字段。

## 核验示例

- 正例　两幅图均引同一条目同一修订版，分别标注档案模型与作者示意图。清点为两幅图、一条档案记录。
- 反例　补充图注明来自计算预测，正文却把整图称为直接观测。该部分应标为预测，观察性表述缺依据。

依据　[RCSB PDB 标识体系](https://www.rcsb.org/docs/general-help/identifiers-in-pdb) · [EMBL-EBI 模型质量指标](https://www.ebi.ac.uk/training/online/courses/analysing-evaluating-macromolecular-models/global-quality-assessment/key-global-validation-metrics/metrics-based-on-experimental-data-fit/key-things-alphafold/)
