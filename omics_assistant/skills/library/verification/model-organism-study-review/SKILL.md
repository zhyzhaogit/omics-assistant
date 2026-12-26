---
name: model-organism-study-review
description: 核对模式生物研究的发表来源、图表分母和独立观察单位。Model organism figures and experimental units.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 已发表模式生物论文、对应图注和样本量及排除说明，离线读取汇总材料
aliases: 模式生物,模式动物,动物论文,模式生物图注,动物研究,图中点数,独立观察单位,重复测量,model organism,animal study,experimental unit,animal count,figure denominator,animal counts,animal experiments,animal cohorts
---
# 研究数据来源审阅

把每个待引用的子图单列。先辨认论文、补图版本和图注中 n 的含义，再判断统计描述能支持哪一级结论。只使用已发表的图表、汇总数与报告说明。

## 从图中点数追到独立单位

- 按图注记录每个点、每根柱和误差线分别代表什么，区分个体、群组、同一个体的重复记录及汇总值。个体数也可能不同于作者定义的独立分析单位。
- 对照正文、图注和附表的纳入数、排除数以及终点可用数。若同一批个体跨面板出现，记录共享关系，避免将多张图的 n 直接相加。
- 查看误差线标作 SD、SE 还是区间，注明是否交代重复记录的处理。只有单张汇总图时，无法凭误差线反推独立样本量或个体分布。
- 限定结论到论文报告的物种、群体和结局，明确跨物种外推缺少的证据。

## 交付与停止

交付每张图的文献标识、子图、图注单位、点数、独立单位数及限制。遇到 n 定义相互矛盾时，列出冲突位置，停止精度与独立性推断。

## 核验示例

- 正例（模拟图注）　12 个个体各有 3 次记录，图中 36 个点，作者明确按个体汇总。记录 36 次观察、12 个独立个体。
- 反例（模拟图注）　图 1 和图 2 明确使用同一组 12 个个体。汇报两图合计 24 个独立个体，重复计数。

## 一手出处

[Percie du Sert 等，ARRIVE 2.0 原始声明，2020](https://pubmed.ncbi.nlm.nih.gov/32660541/)，Essential 10 中的研究单位、样本量、排除及结果条目。
