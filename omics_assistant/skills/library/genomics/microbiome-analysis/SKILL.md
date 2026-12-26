---
name: microbiome-analysis
description: 去标识群落丰度汇总与多样性口径核验。Microbiome diversity and abundance summaries.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: analysis
requirements: 去标识的非负丰度汇总表、分类层级及总量定义，使用 Python/SciPy
aliases: 微生物组,群落统计,相对丰度,多样性,丰度总和,香农指数,microbiome,community composition,relative abundance,Shannon diversity,Bray-Curtis,abundance profiles,community distance
---
# 群落丰度与多样性口径

限去标识的现成样本 × 匿名类别汇总数字。确认类别互斥且处于同一层级，记录总数、比例或百分数口径、未分类项、舍入精度及是否只展示前几项。父类小计与子类不能共同进入总量。

## 核对样本内与样本间指标

1. 核查每行有限、非负及合计。计数行记录总量 T，比例和百分数分别按 1 和 100 检查，允许误差以原表精度为据。缺测与观测为零分开。总量为零、负值或遗漏类别口径不明时，暂停该行完整群落指标。
2. 对完整行取 pᵢ=xᵢ/T，按 H=−Σpᵢ ln pᵢ 算 Shannon 熵，零项贡献为零。以 2 为底的结果单位为 bit。记录非零类别数。将多个类别合为“其他”会改变计算粒度。
3. 样本间按相同列键对齐。在相对丰度口径下 Bray–Curtis 距离为 Σ|pᵢ−qᵢ|/2。保留原表使用计数还是比例的区别。交付样本总量、覆盖与熵表及带键距离矩阵，核验对称性和有效对角线为零。

正例：(2,2) 与 (20,20) 的总量分别为 4 和 40，H 均为 ln 2≈0.6931，比例距离为 0，原计数距离为 36/44。

反例：只展示两个类别 40% 和 30%，剩余 30% 组成未知。重新缩放这两项所得的熵不能报告为完整群落熵。

出处：SciPy [Shannon entropy](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.entropy.html)和[Bray–Curtis](https://docs.scipy.org/doc/scipy/reference/generated/scipy.spatial.distance.braycurtis.html)。
