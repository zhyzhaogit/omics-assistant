---
name: bulk-rnaseq-differential-expression-multi-method
description: 复核多方法差异表达结果的共同检验范围、方向和显著交集。Compare bulk RNA-seq differential expression results across methods.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: analysis
requirements: 同一批样本的多份差异汇总表、比较定义和软件记录，可离线做表格运算
aliases: 差异结果对照,多方法比较,差异表达交集,方向一致性,共同显著,DESeq2,edgeR,limma-voom,DE concordance,sign agreement,adjusted p values,shared hits,检验集合,显著列表,检验集,方法间交集,method overlap,significant lists,tested sets,RNA-seq methods
---
# 多种差异表达方法的结果对照

先把各表的来源写成一行记录，包含软件和版本、样本集合、协变量、配对方式、对照方向、效应单位、收缩状态及校正范围。比较对象限已生成的汇总统计。仅比较估计同一效应的表。对于完全反向的同一 log₂ 比值，保留原值并在对照列取相反数，标明转换。交互项和主效应分开列。

## 如何解释重叠数

按稳定条目标识检查每个方法的唯一性。先用并集列出缺行、过滤、效应缺失和校正值缺失，再以所有方法都有有限效应和有效校正值的条目组成共同可判集合。在该集合内按约定阈值分别统计各方法显著数、共同显著数、其中同向数。零效应单列。两方法的显著集 Jaccard 系数取交集数除以并集数，并集为空时留空。同批样本的多种算法共享数据，不能把投票数换算成独立重复数。

交付方法版本表、覆盖缺口表及上述计数和分母。仅有显著榜单时只能给榜单交集。方向、样本身份或校正口径缺失时，停止相应的一致性判定，列出待补字段。

正例：共同可判 5 项，约定调整后 P<0.05。甲显著 3 项、乙显著 4 项，共同显著 2 项。两项在两表中的效应均非零，统一对照后恰有 1 项反向，则 Jaccard 为 2/5，同向共同显著 1 项。

反例：乙仅提供前十名，甲有 3 项未出现在乙榜单。将这 3 项计作乙检验后不显著会低估交集，应标为结果未知。

依据：[Rapaport 等，2013，多方法 RNA-seq 基准研究](https://pmc.ncbi.nlm.nih.gov/articles/PMC4054597/)。
