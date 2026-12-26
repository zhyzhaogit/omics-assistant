---
name: mendelian-randomization-twosamplemr
description: 核对双样本孟德尔随机化的方向、缺项和敏感性。TwoSampleMR harmonisation, sample overlap and sensitivity results.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: analysis
requirements: 已生成的暴露与结局统计、对齐记录、研究来源和敏感性报告，离线计算环境
aliases: 孟德尔随机化,双样本MR,效应等位基因,工具变量,水平多效性,留一法,TwoSampleMR,Mendelian randomization,MR Egger,IVW,harmonisation,leave one out,双样本,方向校对,two-sample MR,effect alignment,allele harmonization,instrument sensitivity
---
# 双样本遗传统计

确认暴露与结局的单位、事件编码、参考版本、效应等位基因、另一等位基因、效应及标准误。保存各自研究编号、样本来源与重叠人数声明。对照工具清单给出原始、重复、结局缺失、方向不确定、其他排除和最终保留数，按唯一键核算，避免同一剔除项被扣两次。

## 从对齐清单核对双样本估计

在已确认同一链向且两等位互换的记录上复核加性效应反号。比值尺度先核实原报告使用的对数转换。对非零暴露效应核对单项比值为对齐后结局效应除以暴露效应。逐栏比较主分析、加权中位数、异质性、Egger 截距和逐项剔除结果的样本范围与区间。缺少某检验时注明未报告或不可估计。

交付对齐差异、人数重叠说明与敏感性对照表。回文位点方向缺证时暂停该项。重叠未说明或剔除单项导致方向逆转时，保留估计并限制稳健性表述。单项检验未显著不能证明假设全部成立。

## 核验示例

- 正例　已确认两表等位顺序互换。暴露效应 0.2，结局原值 −0.1，反号后单项比值为 0.5。
- 反例　起始 12 项，结局缺 2 项，另有 1 项方向不明，报告却保留 10 项。按互斥排除应为 9，暂停合并解释。

依据　[TwoSampleMR 作者对方向统一的说明](https://mrcieu.github.io/TwoSampleMR/articles/harmonise.html) · [STROBE-MR 原始声明](https://pubmed.ncbi.nlm.nih.gov/34698778/)
