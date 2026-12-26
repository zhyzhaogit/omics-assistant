---
name: cell-model-validation-review
description: 复核已发表细胞模型的外部验证、误差口径与适用范围。Cell model evaluation, held-out error and generalization.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 论文和补充表、已有数据划分重叠统计、误差与基线摘要，离线文献和表格环境
aliases: 细胞模型,预测误差,独立测试集,外部验证,数据泄漏,误差汇总,泛化范围,cell model,held-out donors,test set leakage,MAE,RMSE,external validation,baseline error
---
# 预测结果独立复核

## 先读论文声称能推广到哪里

摘录论文具体主张、预测终点、量纲、适用人群及比较基线。由方法和附表核对训练、选择模型及最终测试各使用了多少独立供体、研究或中心。检查同一人的不同记录、重复发布的数据和预处理统计是否跨集合共享。细胞互斥只能支持细胞层面的分离，声称推广到新供体还需供体交集证据。

## 从汇总表还原误差

在测试子组互斥、终点尺度相同且按观测等权时，用各组样本量加权平均 MAE。合并 RMSE 时先平方各组 RMSE，按样本量加权后再开方。供体等权的结果另列。检查基线与模型是否覆盖相同测试集、缺失项及权重；比较区间需注明重抽样单位。仅有两条边际区间时保留差异显著性未知。

交付按主张列出的划分证据、误差复算、基线可比性和适用边界。若测试集参与选模，撤回独立测试表述；缺少组大小时停止计算总体加权误差。仅审阅已发表结果。

**正例** 两个互斥测试组含 3、1 个同尺度观测，RMSE 为 2、4，均来自训练与调参未覆盖的供体。合并均方误差为 (3×4+1×16)/4=7，总 RMSE 为 √7，约 2.646。

**反例** 作者把 100 名训练供体的其他细胞留作测试，测试集 20 名供体全部在训练中出现。即使误差很小，新供体测试人数仍为 0，无法支持跨供体推广。

方法依据：[Kapoor 与 Narayanan，2023，数据泄漏分类和复现研究](https://doi.org/10.1016/j.patter.2023.100804)。
