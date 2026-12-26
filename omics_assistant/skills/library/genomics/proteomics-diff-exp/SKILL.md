---
name: proteomics-diff-exp
description: 蛋白组两组定量差异、缺失与校正复核。Differential protein abundance and missingness.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: analysis
requirements: 匿名蛋白定量汇总表、独立分组、尺度与缺失定义，使用 Python/SciPy
aliases: 蛋白质组差异,蛋白丰度,差异蛋白,蛋白组缺失,有效样本数,定量蛋白组,proteomics,differential abundance,protein intensity,missing protein values,Welch test,差异蛋白组,蛋白强度,per-protein,protein abundance,protein-level,missing intensities,protein groups
---
# 两组蛋白定量差异核验

使用已有匿名蛋白组级定量值或每组有效 n、均值、样本标准差。确认统计单位是独立个体，记录分组、参照、技术重复汇总规则、尺度及归一化历史。同一蛋白组的多个标识保留原组键。配对或重复测量资料需另按个体核对。

## 逐行恢复有效分母

- 按组列出计划人数、有效人数、缺失比例与已填补数。区分未检出、未测、零和已填补值，保留原表。缺失集中在某组时单列可比性问题。没有原始缺失标志时无法审查填补影响。
- 在已确认的 log2 尺度上算目标组均值减参照组均值，2 的该次方为几何均值比。两独立组满足均值比较条件时，可按 Welch 方法复算，标准误为 √(s₁²/n₁+s₀²/n₀)。任一组 n<2 或标准误为零时暂停该行检验。整组缺测时效应也留空。
- 交付逐项有效数、效应、区间、原始 p、校正值和无法估计原因。按事先声明的过滤及检验族重算 BH，单列有效检验数。区分蛋白鉴定错误率与组间差异检验的校正列。

正例：log2 目标组 (4,6,缺失)，参照组 (2,4,3)，有效数 2 和 3，差值 +2，几何均值比 4。另核对同一族 p=(0.02,0.03,0.9)，BH 为 (0.045,0.045,0.9)。

反例：参照组三项均缺失，填零后声称差值 +5 应判错。保留 0/3 的观测覆盖，效应与检验留空。

出处：[Lazar 等，2016，蛋白定量缺失机制](https://doi.org/10.1021/acs.jproteome.5b00981)及[R stats · Welch 检验](https://stat.ethz.ch/R-manual/R-devel/library/stats/html/t.test.html)。
