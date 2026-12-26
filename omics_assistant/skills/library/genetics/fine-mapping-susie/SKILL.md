---
name: fine-mapping-susie
description: 审查 SuSiE 精细定位可信集的位点顺序和后验覆盖。Fine mapping, credible sets, LD order and PIP.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 已有位点顺序表、LD 轴标签、单效应后验表及可信集报告，离线统计环境
aliases: 精细定位,可信集,可信集合,位点错位,后验覆盖,连锁不平衡,SuSiE,fine mapping,credible set,LD matrix,PIP,posterior coverage
---
# 精细定位结果复核

锁定参考组装、区域边界及坐标约定、分析批次、LD 参考人群和软件版本。保留区域内变异键及有序索引。逐项比较统计表、LD 行列和后验表的位点顺序与等位编码，报告首个不一致索引。集合相同与维度相同都不足以证明顺序正确。

## 按单个效应核算可信集覆盖

对报告中的每个效应，读取该效应的 alpha 权重，核对有限性、非负性及含空模型时的质量分配。确认成员唯一、均在分析区域内，逐成员相加得到该集合的后验质量，与报告目标及实际覆盖对照。跨效应的边际 PIP 不能代替该行 alpha。记录纯度筛选及合并重复集合的说明。

交付效应号、成员数、目标与实得覆盖、排除原因和轴核对表。顺序错位先停止覆盖结论。缺单效应权重时只检查成员和范围。若舍入误差可改变达标判断，要求原精度。

## 核验示例

- 正例　同一效应的权重为 0.60、0.35、0.05，顺序一致，前两项组成的集合达到 0.95 的目标。
- 反例　统计表顺序甲乙丙，LD 两轴顺序乙甲丙。即使均有三项也须在首项报告错位，停止按位置核验。

依据　[susieR 作者的可信集和后验概率说明](https://stephenslab.github.io/susieR/reference/susie_get_methods.html)
