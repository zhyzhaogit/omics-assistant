---
name: lipidomics-summary-stats
description: 脂质组类别汇总、量纲与校正列核查。Lipid class totals, units and adjusted statistics.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: analysis
requirements: 已有脂质汇总表、分类层级、单位和检验族说明，使用 Python/pandas 与 SciPy
aliases: 脂质组,脂类汇总,脂质类别,脂质浓度,单位转换,重复计数,lipidomics,lipid class,lipid species,lipid abundance,class totals
---
# 脂质组汇总表的量纲与层级

读取已给出的匿名条目、类别路径、汇总层级、单位、归一化分母、有效数、缺失标志和原始及校正 p 值。保留原命名粒度。相同总组成可能包含多条精细注释，缺少对应依据时暂停合并。

## 核对总量与检验族

- 仅在线性尺度、同一分母、同一观测范围内换算相容单位。质量和物质的量之间缺少换算依据时分表。相对强度与绝对浓度分开。各条目样本集不同的均值不能直接当作同一人群的类别总量。
- 按同一观测单位选择互斥明细，先查重复键，再按类别求和。已有小计用于核对差额，排除在加总之外。区分真零、未测和低于报告限。明细不全时报告已知小计和覆盖项数，完整总量留空。
- 恢复原检验族及过滤记录。若原方法为 BH，在该族全部有效 p 上校正后按键回填，核对舍入精度。只有显著行时停止重算。交付单位换算表、分层差额表、缺失计数和逐项校正偏差。

正例：同一样本两项为 1 µmol/L 和 500 nmol/L，类别小计 1.5 µmol/L，差额为 0。仅这两项构成检验族时，p=(0.01,0.04) 的 BH 值为 (0.02,0.04)。

反例：把小计再加进明细得到 3 µmol/L，应标记重复计数。若第二项缺测，只能报告已知 1 项。

出处：[Liebisch 等，2020，LIPID MAPS 层级命名](https://doi.org/10.1194/jlr.S120001025)及[R stats · p.adjust](https://stat.ethz.ch/R-manual/R-devel/library/stats/html/p.adjust.html)。
