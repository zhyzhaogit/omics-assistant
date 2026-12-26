---
name: gwas-to-function-twas
description: 对照 GWAS 与 TWAS 汇总统计的版本、方向和队列重叠。Transcriptome-wide association, trait coding and sample overlap.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: analysis
requirements: 已有 GWAS 与 TWAS 两份统计表、模型说明、队列来源及编码字典，离线计算环境
aliases: 遗传关联,转录组关联,表达关联,性状方向,样本重叠,表达权重,GWAS,TWAS,expression association,trait coding,cohort overlap,predicted expression
---
# 遗传关联与功能证据

为两表分别记录研究编号、样本来源、祖源描述、表型定义、单位、参考组装和发布时间。TWAS 还需组织、权重批次、训练队列与关联检验使用的 GWAS 版本。保留已有的区域映射及其来源，列出一对多匹配。逐位点效应与每单位预测表达效应有不同统计单位。

## 性状与表达的方向如何对齐

先检查同一表型的正方向。仅当连续性状明确整体反号且量纲相同时，将效应 β 改为 −β，区间 [L, U] 改为 [−U, −L]，标准误不变。对采用 Wald 统计量的检验，用 β/SE 核对报告的 Z，记录舍入精度。记录每个组织的检验数、校正范围和阈值。将共享 GWAS、训练集交叠和独立复核分别标注。

交付两表版本对照、方向变换记录、分组织统计和重叠声明。若模型版本或编码不明，停止方向归并。缺队列清单时独立性写未知。共同区域的关联仅支持进一步文献审查，不能单凭符号推断中介关系。

## 核验示例

- 正例　同一 TWAS 检验用反向性状，效应 −0.4，标准误 0.2。统一方向后效应 0.4，Z 为 2，原双侧 P 值不变。
- 反例　某 GWAS 位点效应为正，同区 TWAS 的 Z 为负，据此宣称结果矛盾。两者解释变量不同，不能直接比较符号。

依据　[Gusev 等关于 TWAS 汇总统计的原始研究](https://doi.org/10.1038/ng.3506)
