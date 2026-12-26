---
name: scrna-trajectory-inference
description: 审阅已有单细胞拟时序排序的根、分支方向与供体不确定性。Pseudotime trajectory and lineage ordering review.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 现成分支与分区摘要、根节点说明、分箱供体数和已有稳定性统计，离线读表
aliases: 拟时序,伪时间,轨迹方向,根节点,分支覆盖,排序稳定性,起点选择,不可达,pseudotime,trajectory root,lineage ordering,branch stability,Monocle,unreachable cells
---
# 轨迹统计结果复核

## 方向来自哪里

记录已有结果的算法版本、分区、分支、起点依据及数值增大的含义。把外部时间标签与由排序本身定义的早晚分开。对按根节点图距离报告的结果，逐分区核对有限值、不可达值和其他缺失。不可达值单列，不能排到末端。多个根或分支使用各自尺度时，限定在可比区间内解释次序。

## 哪些供体支撑排序

从已有分箱统计核对首尾箱的独立供体数、共同供体数和最大单一供体占比。若两端由不同供体构成，提示供体构成与顺序混杂。对已有重抽样摘要记录抽样单位、方向对齐规则、分支匹配次数和顺序一致次数。按成功匹配次数计算条件一致率，同时报告全部尝试中的匹配率。

交付方向注释表、分区缺失表和稳定性分母。根未说明时只描述无向结构；缺供体级统计时停止评价跨供体稳健性。拟时序距离缺少实测时间标尺时不能换算成小时。

**正例** 已注明起点，首尾箱均含同三名供体。20 次供体重抽样中 16 次匹配到同一分支，12 次保留原次序。匹配率 80%，条件一致率 75%，全部尝试中同时满足两项的占 60%。

**反例** 一分区共 50 条，40 条有限、10 条为无穷。把后 10 条写成“最晚的 20%”会误读不可达状态，需撤回这项排序。

方法依据：[Monocle 3 团队关于根、图距离与不可达分区的说明](https://cole-trapnell-lab.github.io/monocle3/docs/trajectories/)。
