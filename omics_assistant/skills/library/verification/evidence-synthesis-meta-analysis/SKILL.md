---
name: evidence-synthesis-meta-analysis
description: 证据综合与荟萃分析，核验合并效应和异质性。Pool study estimates and review uncertainty and missing evidence.
license: Apache-2.0
version: 1.1.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: analysis
requirements: 独立研究提取表、可比效应量及同尺度标准误
aliases: 证据综合,荟萃分析,合并效应,随机效应,森林图,异质性,发表偏倚,漏斗图,meta-analysis,meta analysis,pooled estimate,random effects,heterogeneity,forest plot,publication bias,合并估计,效应量,合并分析,研究间差异,总体效应,研究间变异,pooled effects,combine studies,pooled odds ratio,random-effects model,合并风险比,合并比值比,重复队列,I²,I-squared,pooled risk ratio,pooled hazard ratio,study overlap
---
# 证据综合与荟萃分析

从已有研究提取表核对研究及队列 ID、比较方向、结局、随访时点、效应量及单位、标准误 SE、置信水平和来源。逐项列出排除原因。重复队列、共享对照或相关多行未解决前停止独立加权。效应缺失、非有限或 SE 缺失、非有限、非正时先核查。按原区间方法和置信水平核对 SE 与区间。

均数差 MD 要求可比单位。比值量在对数尺度合并，SE 也须对应对数尺度，展示时同时反变换估计和区间。不可比效应分列。少于两项独立研究时逐项描述。

## 逆方差合并

说明模型选择理由，记录实际软件和版本、异质性估计器与区间方法。若采用 DerSimonian–Laird 随机效应模型，按以下顺序复算：

1. 对 k 项独立估计 y，令 w=1/SE²，m=Σ(wy)/Σw，Q=Σ[w(y−m)²]，df=k−1。I²=100%×max(0,1−df/Q)，Q=0 时记 0%。
2. C=Σw−Σ(w²)/Σw，若 C≤0 停止。τ²=max(0,(Q−df)/C)。用 W=1/(SE²+τ²) 得合并值 Σ(Wy)/ΣW。正态近似 95% 区间为合并值 ±1.96/√ΣW，研究很少时说明区间与异质性估计的不确定性。
3. MD 汇总可写入 `meta_results.csv`，含 k、pooled_md、ci_lo、ci_hi、tau2、i2（百分数）。核对森林图方向、区间与合并值，检查单项研究影响及有实际意义的差异。

复算例：三个独立 MD 为 0、2、4，SE 均为 1。Q=8，τ²=3，I²=75%，合并值 2，正态近似 95% 区间约为 [−0.2632, 4.2632]。

## 缺失证据

对照注册、方案与实际报告结局。独立研究 k < 10 时，漏斗图不对称检验功效不足，跳过 Egger 等正式检验。较大集合也要检查 SE 是否有足够跨度及检验与效应尺度是否匹配。异质性也可产生小样本效应，证据不足时发表偏倚仍未确定。

方法依据：Cochrane Handbook [第 10 章，合并与异质性](https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-10)及[第 13 章，缺失证据](https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-13)。
