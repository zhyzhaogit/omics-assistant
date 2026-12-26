---
name: methods-landscape-review
description: 比较同任务方法学文献的基准、版本和指标方向。Methods landscape review, benchmark comparability and metric direction.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 方法论文、版本说明、基准结果与评测定义，离线表格阅读环境
aliases: 方法学综述,方法横评,基准比较,排行榜,评测版本,指标方向,公平比较,benchmark,methods comparison,leaderboard,metric direction,software versions
---
# 方法学综述中的同任务比较

用一句话写明输入、预测或估计对象、评价单位和预期用途。逐篇登记算法与软件版本、评测数据版本、划分编号、真值来源、训练信息可见范围、调参预算和有效测试数。把方法作者自评与独立复评分别标注。只有同名数据集时仍需查核删改记录与测试子集。

## 对齐评分再解释名次

为每个指标记录计算定义、越大或越小越好、单位、宏平均或微平均、阈值约定和失败处理。AUPRC 的比较须检查阳性比例。对运行时间核对硬件、并行度及是否包含预处理。缺项留空，单列评测失败的次数及原因。

对同一批测试任务，若越小越好，定义 A 相对 B 的改善量为 B−A，越大越好则取 A−B。先逐任务作差，再报告共同任务数、差值中位数及范围。保留原分数。重复划分共用观测时说明相关性，避免把每折当成独立研究。版本变化造成名次翻转时分别展示两版结果。

交付方法版本表、可比任务矩阵和逐任务差值表。若测试划分、指标定义或分母无法对齐，则停止跨文献排名，仅描述各自已验证的范围。

正例：同一版本、同一测试划分下，两个任务的 MAE 为 A=(2,5)、B=(3,4)。改善量为 +1 和 −1，中位数 0，各胜一次。

反例：A 在旧版随机划分报告准确率 0.93，B 在新版独立划分报告宏 F1 为 0.89。直接判 A 领先 0.04 缺少共同指标与共同样本。

方法依据：[Weber 等，2019，计算方法基准评测准则](https://doi.org/10.1186/s13059-019-1738-8)。
