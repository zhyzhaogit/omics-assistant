---
name: structure-model-report-review
description: 审查公开结构预测报告的置信度、版本和不确定性。AlphaFold model confidence, pLDDT and predicted aligned error.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 已发表预测摘要、模型版本、置信度统计和图例，离线文献阅读环境
aliases: 结构预测报告,模型置信度,局部可信度,预测误差,相对位置,AlphaFold,pLDDT,PAE,model confidence,predicted aligned error
---
# 结构预测报告核验

记录报告 DOI 或公开条目、提供者、模型系列与版本、数据库发布批次、统计对象和缺失范围。核对图例写明的是均值、中位数还是达到作者阈值的比例。只审查已经给出的统计表和论文证据。

## 检查预测报告的置信度表述

对 AlphaFold2 报告，pLDDT 是 0 至 100 的局部置信指标。PAE 以 Å 表示相对位置的预期误差，需核对对齐参照和读图方向。较高的平均局部置信度无法单独支持整体相对位置准确。合并分段均值前确认各段互斥、覆盖范围一致并使用有效计数加权。

交付版本卡、每项主张所需指标、实际报告指标及无法判断的部分。缺版本时停止跨版趋势分析，缺相对误差资料时保留局部结论并标明整体不确定。

## 核验示例

- 正例　两个互斥部分各有 80 和 20 个有效评分，均值 90 和 50。总体均值为 82，仍应披露低分部分。
- 反例　报告把平均 pLDDT 92 写成整体构型有 92% 正确概率。分值含义不支持这种概率解释。

依据　[EMBL-EBI 的 pLDDT 说明](https://www.ebi.ac.uk/training/online/courses/alphafold/inputs-and-outputs/evaluating-alphafolds-predicted-structures-using-confidence-scores/plddt-understanding-local-confidence/) · [PAE 说明](https://www.ebi.ac.uk/training/online/courses/alphafold/inputs-and-outputs/evaluating-alphafolds-predicted-structures-using-confidence-scores/pae-a-measure-of-global-confidence-in-alphafold-predictions/)
