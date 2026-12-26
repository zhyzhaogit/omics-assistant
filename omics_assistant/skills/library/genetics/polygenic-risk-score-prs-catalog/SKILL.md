---
name: polygenic-risk-score-prs-catalog
description: 审计多基因评分研究的权重版本、研究人群与外部验证。PGS Catalog, PRS portability and external validation.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 公开 PGS 元数据、权重文件版本说明、开发及评价人群汇总和论文，离线表格环境
aliases: 多基因评分,多基因风险评分,人群迁移,外部验证,权重版本,评分校准,PGS Catalog,PRS,polygenic score,ancestry portability,validation cohort,calibration
---
# 人群评分资料审计

从 PGS 编号追到论文、权重发布日期、文件摘要、参考组装、权重类型和声明条目数。区分原始权重与坐标统一版本。连接评价记录时核对实际使用版本、表型定义、预测时窗与样本集标识，保留论文附表位置。仅审计研究级汇总。

## 同一个评分是否在独立人群中评估过

把发现、调参、内部留出和独立评价队列分列，记录论文中的人群描述、年龄范围、例数和事件数。交叉检查共享生物库及重复纳入声明。分别列出区分度及区间、校准斜率或截距、比较基线与协变量。不同结局或时窗的表现分开展示。

交付评分版本到评价队列的矩阵和外部验证边界。若文件版本不明、重叠未说明或只见内部拆分，暂停独立验证结论。仅有 AUC 时校准一栏留为未报告，结果限定在已研究的人群。

## 核验示例

- 正例　同一权重摘要在开发队列之外另有 800 人评价，论文声明无交叠，结局和时窗一致。可列为该人群一次独立评价。
- 反例　同一批样本的十折交叉验证被写成十个人群外部验证。应记为一次内部重采样方案。

依据　[PGS Catalog 评分文件、版本和评价元数据](https://www.pgscatalog.org/downloads/)
