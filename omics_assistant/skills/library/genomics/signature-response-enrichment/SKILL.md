---
name: signature-response-enrichment
description: 已报告响应特征的分方向富集和检验族核验。Directional response signature enrichment.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: analysis
requirements: 匿名响应方向表、完整可评估背景和预定义集合，使用 Python/SciPy
aliases: 响应特征集,方向性富集,响应富集,上调下调,签名重叠,多重比较,response signature,directional enrichment,signature overlap,upregulated set,downregulated set,directional signatures,signature hits,signature correction
---
# 响应特征集合的方向性核验

读取已有匿名响应分类、原报告的方向定义与筛选规则、所有可评估特征 ID 以及预先确定的集合。确认比较两端和集合版本。只有命中列表、缺失背景或集合由同一结果事后筛出时，限于描述交集。连续排序分数没有预定切分时暂停计数检验。

## 重建集合 × 方向的检验表

- 同一对比内按键去重，同一特征同时记为升降时先核对来源。中性项留在可评估背景内。列出背景外响应项并暂停有冲突的比较。每个集合与背景取交集，记录落空集合及预定排除理由。
- 设背景大小 N，某方向响应数 n，背景内集合大小 K，方向命中数 x。在等概率抽取假设下，期望 nK/N，单侧富集 p=P(X≥x)，X 服从超几何分布。对 0<n<N、0<K<N 的有效比较报告 x、期望和观察与期望之比。记录相关特征对抽样解释的限制。
- 按原假设族列出全部集合与方向组合，保留零命中项。输出逐项 N、n、K、x、原始 p、BH 值、族大小与过滤明细。若原报告分方向校正，单列各族分母。

正例：背景 ABCD，上升 AB，下降 CD，集合 AAB 和 AC，去重后大小均为 2。按集合内先升后降，命中为 (2,0,1,1)，上尾为 (1/6,1,5/6,5/6)，合计 4 项 BH 后为 (2/3,1,1,1)。

反例：去掉零命中项再校正，最小校正值变成 1/2，与约定的四项检验族不符。

出处：R stats [超几何上尾](https://stat.ethz.ch/R-manual/R-devel/library/stats/html/Hypergeometric.html)及[BH 校正](https://stat.ethz.ch/R-manual/R-devel/library/stats/html/p.adjust.html)。
