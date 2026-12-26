---
name: functional-enrichment-from-degs
description: 差异基因的通路与功能富集复核。Test gene set over-representation against a measured background.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: analysis
requirements: 统一标识的候选基因、受检背景及注释集合表
aliases: 功能富集,通路富集,差异基因富集,背景基因,超几何检验,过度代表,ORA,GO enrichment,pathway enrichment,gene sets,over-representation,hypergeometric test,gene universe,通路,基因集,差异列表,过度表示,overrepresented,overrepresentation,GO terms,pathways,over-represented,gene set enrichment
---
# 已筛选列表的功能富集

适用于已有候选列表的过度代表分析（ORA）。要求候选 ID、实际有机会入选的受检背景和已提供的集合成员表。确认物种、ID 体系、注释版本、筛选阈值和方向。只有排序分数或缺少背景时暂停 ORA。若入选机会受明显检测偏差影响，说明等概率抽样假设的限制。

## 分母与检验

1. 分别报告重复 ID、未映射和一对多映射。按唯一 ID 计数，集合内去重。背景外候选先核查来源，混用背景时停止。每个注释集合与同一背景取交集，记录损失及预先规定的集合大小过滤条件。
2. 记背景大小 N、候选数 n、背景内集合大小 K、重叠数 x。空背景、空候选或 n=N 时无法区分富集。对有效集合报告重叠 ID、期望 nK/N 和富集倍数 xN/(nK)。单侧超几何上尾为 P(X≥x)，用 SciPy `hypergeom.sf(x-1,N,K,n)` 或 R `phyper(x-1,K,N-K,n,lower.tail=FALSE)`。
3. 对预定检验族的全部有效集合做 BH 校正，保留零重叠项。分方向分析时写明校正范围。导出每项 N、n、K、x、倍数、p、padj 和检验总数，记录实际软件版本。富集仅描述重叠程度。

复算例：背景 ABCDEF，候选 AB，集合 AB、AC、EF。枚举 15 对，尾概率依次为 1/15、9/15、1，BH 后为 0.2、0.9、1。

方法依据：[R stats · 超几何分布](https://stat.ethz.ch/R-manual/R-devel/library/stats/html/Hypergeometric.html)及[多重校正](https://stat.ethz.ch/R-manual/R-devel/library/stats/html/p.adjust.html)。
