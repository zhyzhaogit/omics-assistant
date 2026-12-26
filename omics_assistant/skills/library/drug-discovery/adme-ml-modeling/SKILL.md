---
name: adme-ml-modeling
description: 评阅既有药代性质预测的独立测试表现、泄漏和误差区间。ADME model validation, split leakage and external test error.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 已发表划分记录、交集计数及分组误差汇总，离线表格环境
aliases: 药代性质预测,药代模型评估,测试集重叠,独立测试,外部验证,数据泄漏,误差区间,ADME model,test set leakage,external validation,scaffold split,holdout error,清除率预测,系列重叠,clearance prediction,ADME uncertainty,series split
---
# 药代性质模型的测试证据

只审阅已完成的评测。按性质终点分别记录模型版本、尺度、来源机构、数据发布日期及训练、调参、最终测试的独立计数。索取原报告中按稳定实体编号、系列或来源分组的交集统计。表行去重只能排除重复行，无法证明相同实体的重复测量已隔离。

## 判断测试集支持的结论

核查测试来源是否独立于模型选择。若多个版本反复依据同一测试榜单选优，注明选择偏倚。随机留出、按系列留出、按时间留出和独立机构验证分别报告。明确哪些组在训练中已见，哪些组仅在测试中出现。

同一终点同一尺度下，按各组绝对误差和之和除以总有效数复算微平均 MAE。等权组平均回答的是典型组表现。核对误差区间的置信水平、独立抽样单位和计算方法。若同系列存在相关性，逐行重抽所得区间需标记局限。各折标准差也不能直接充当外部误差的置信区间。

交付按终点分层的测试来源表、交集矩阵、误差与区间复核表。交集资料缺失时停止判断测试集是否独立。只有总体均值时保留点估计，区间列标记无法复算。

正例：两组有效测试数为 8 和 2，绝对误差和为 4 和 3。微平均 MAE 为 0.70，等权组平均为 1.00。两种口径可同时成立。

反例：报告称 100 个测试实体全新，附表显示其中 12 个也在训练集中。即便总体 MAE 很小，也无法把它当作其余 88 个实体的独立误差。

方法依据：[Wu 等，2018，MoleculeNet 的评测指标和数据划分](https://doi.org/10.1039/c7sc02664a)。
