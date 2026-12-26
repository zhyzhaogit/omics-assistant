---
name: coexpression-network
description: 表达共变关系、模块稳定性与异常值复核。Coexpression correlations and module stability.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: analysis
requirements: 匿名特征汇总矩阵、独立观察键和已有模块标签，使用 Python/SciPy
aliases: 共表达网络,相关矩阵,模块稳定性,异常样本,相关方向,共变关系,WGCNA,coexpression,correlation network,module stability,influential samples,离群样本,模块保留,module preservation,module membership,outlier sensitivity
---
# 共表达关系与模块稳定性

审查已汇总的匿名数值矩阵和现成模块划分。确认行代表独立观察、列为唯一特征，记录变换尺度、批次、缺失策略、模块版本和网络是否保留符号。重复测量按受试者整体处理。

## 边与模块分别核验

1. 对预定特征对报告共同有效数 n、Pearson r 及 Spearman 秩相关。常量列、配对值不足三对时只列原因。检查散点和批次分层，区分负相关与弱相关。绝对值网络会把强负相关也视作强连接。
2. 逐一留出受试者复算相关系数，记录范围、符号翻转和无定义次数。保留全样本结果。极端点影响大时先核对数据依据，避免仅因改变结论而剔除。
3. 有重算的模块成员表时，限定共同可评估特征，按成员集合匹配。报告原模块与重算模块的最大 Jaccard 值，即交集数除以并集数，同时列出拆分、合并和未分配数。只有一次划分时，模块稳定性记为未验证。交付相关对敏感性表和成员对应表，区分相关关系与因果结论。

正例：A=(1,2,3,4)，B=(4,3,2,1)，全量和逐人留出均有 r=−1。原模块 ABC 与重算 ABD 的 Jaccard 为 2/4。

反例：A=(1,2,3,10)，B=(3,2,1,10)，全量相关为正，留出末行后 r=−1。把该边标为稳定正相关应判错。

出处：[Langfelder 与 Horvath，2008，相关网络与模块](https://doi.org/10.1186/1471-2105-9-559)。
