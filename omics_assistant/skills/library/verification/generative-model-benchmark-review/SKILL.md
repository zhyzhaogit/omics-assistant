---
name: generative-model-benchmark-review
description: 审查已发表生成模型基准的样本重叠、验证集来源和泛化声明。Generative model benchmark leakage and validation claims.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 已发表基准表、数据版本及划分说明、作者公布的重叠统计，离线核查
aliases: 生成模型,生成式模型,生成模型评测,基准泄漏,测试集污染,训练集重叠,外部验证集,泛化声明,generative model,benchmark leakage,test contamination,training overlap,held-out benchmark,generator leaderboard,generative benchmark,model generalization
---
# 生成模型报告审阅

把论文声称的优势写成可核对的一句话，包含基准名称、数据版本、指标方向、比较对象和具体分数。范围限于发表的评测记录及汇总数字。

## 独立性与可比性

1. 从正文与数据说明提取训练、调参和最终测试集的来源、时间和划分单位。分清逐条相同、同一来源的相关记录、测试集参与模型选择三类问题。分别记录作者检查过的范围与未披露项。
2. 如果论文公布训练与测试的交集计数，按测试集的同一计数单位给出交集占比。记录去重发生在划分前还是划分后。不同文件名或不同版本号无法单独证明样本独立。
3. 比较指标定义、有效样本分母、失败项处理、运行次数及汇报的是均值还是最佳值。分数复述、同一基准内可比、独立外部验证分别判定。缺少独立验证时将结论限定到原基准。

## 交付与停止

提供基准来源表、重叠证据、可比指标和收窄后的声明。若只有排行榜截图，停止判断数据独立性与泛化，索取论文附表及数据版本说明。

## 核验示例

- 正例（模拟附表）　500 个测试 ID 中 25 个也出现在训练集。报告“按 ID 计重叠 5%，其余记录的来源独立性未知”，与公开统计一致。
- 反例（模拟附表）　两套基准来自同一库，只给出不同文件名。称二者构成两次独立外部验证，缺少划分依据。

## 一手出处

[Pineau 等，JMLR 2021，NeurIPS 可复现性项目报告](https://www.jmlr.org/papers/v22/20-303.html)，图 8 涵盖数据划分、运行次数和结果汇报。
