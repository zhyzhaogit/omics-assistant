---
name: chip-atlas-peak-enrichment
description: 复核 ChIP-Atlas 区域富集结果的背景、重叠比例和多重校正。Check peak enrichment, fold enrichment and FDR.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: reference
requirements: 现有区域重叠计数、背景说明、组装版本与检验范围，离线表格复算
aliases: 区域富集,峰富集,背景区域,富集倍数,重叠比例,峰重叠,ChIP-Atlas enrichment,peak enrichment,background regions,fold enrichment,overlap fraction,adjusted P,FDR
---
# 区域富集表的分母与校正范围

从结果页和补充表确认参考组装、报告日期、查询集合 A 和背景 B 的来源、纳入总数以及“重叠”的计数单位。核对每个分子是否按命中至少一次的区域去重。若原表只给区间相交次数，不能从次数反推出命中区域数。记录作者是否说明两集合的可观测范围与长度分布。

## 逐列复核

若表注明富集倍数定义为命中率之比，按 (a/A) ÷ (b/B) 复核。命中数必须处于各自分母范围内。背景命中为零时记录原表的零值处理，缺定义则留空。区分原始概率、对数概率和校正后的概率，依据表头还原尺度。区域纳入阈值和结果表的多重检验校正分列记录。

若作者明确使用 BH 且完整给出同一检验族的 m 个原始 P 值，升序排列后从末位向前取 mPᵢ/i 的累积最小值，封顶为 1。只剩筛选后的行时停止重算，注明缺失的检验范围。交付背景说明、分母、倍数复核值、校正方法、检验数和不一致行。

正例：同组装下 12/60 对 10/100，倍数为 2。若完整检验族仅有 0.01、0.04 两个 P 值，BH 结果为 0.02、0.04。

反例：原表注明共 500 次检验，附件只保留两行。把这两行当成全体并给出上述校正结果，无法通过核验。

依据：[Zou 等，2022，ChIP-Atlas 的区域重叠统计](https://doi.org/10.1093/nar/gkac199)；[Benjamini 与 Hochberg，1995](https://doi.org/10.1111/j.2517-6161.1995.tb02031.x)。
