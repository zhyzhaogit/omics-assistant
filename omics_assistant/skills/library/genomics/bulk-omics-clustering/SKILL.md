---
name: bulk-omics-clustering
description: 表达谱样本聚类与同簇复核。Cluster bulk expression profiles and check sample membership.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: analysis
requirements: 已确认尺度的样本表达矩阵、唯一标识和聚类对象
aliases: 表达谱聚类,样本聚类,层次聚类,无监督分型,热图,同簇,样本相似性,bulk clustering,hierarchical clustering,cluster samples,heatmap,co-clustering,dendrogram
---
# 表达谱样本聚类

使用已采集的样本 × 特征数值表。确认聚类对象、行列方向、唯一 ID、表达尺度和预处理历史。重复 ID 或非有限值先列出位置，暂停计算。原始计数需先有适用的归一化及变换依据。核对批次和离群样本，避免把技术差异解释为生物亚型。

## 计算与复核

1. 记录输入维度、剔除的常量列和剩余特征数。若没有变异或不足两个样本则停止。要让各特征同权时按列中心化并除以样本标准差，已标准化的数据避免重复变换。
2. 对连续、尺度可比的表达谱，可用 Euclidean distance 与 average linkage 做层次聚类。两簇的距离取跨簇所有样本对距离的均值。用指定的簇数 k 切树，检查实际簇数。未确定 k 时先展示树状图与候选切分依据。
3. 导出样本 ID、簇标签、各簇大小和树状图，记录实际 Python/SciPy 或 R/stats 版本、距离、连接方法、特征选择和 k。按 ID 对齐后比较每对样本是否同簇。置换输入顺序再算，若距离并列造成分支变化，报告不稳定的样本对。

复算例：可比尺度上 A(0,0)、B(1,0)、C(8,9)、D(8,11)，不再缩放，k=2 时同簇对仅为 A–B、C–D。追加一列常数应在标准化前剔除。

方法依据：[R stats · hclust](https://stat.ethz.ch/R-manual/R-devel/library/stats/html/hclust.html)。
