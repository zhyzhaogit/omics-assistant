---
name: regulatory-network-report-review
description: 审阅已发表转录调控网络的样本维度、参考版本和重复稳定性。Review SCENIC regulon reports and stability summaries.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 论文图表、矩阵维度摘要、参考版本及重复运行计数，离线审阅
aliases: 转录调控,调控网络,调控子,活性矩阵,网络稳定性,重复运行,SCENIC,pySCENIC,regulon,regulatory network,activity matrix,AUCell,run stability
---
# 调控网络报告的维度与稳定性

按图号记录作者给出的数据层级、矩阵两轴含义、独立供体数、汇总单元数、调控集合数、软件版本及引用的参考库版本。检查表格来自细胞级、样本级还是已汇总的分组级。矩阵存储时的行列转置不改变独立观察单位。活性评分、集合数与网络关系数应分别核对。

## 稳定性声明的分母

要求原文说明“重复”指相同资料上的重复计算、供体子集比较还是外部队列验证。记录计划次数、成功次数、可比次数和作者定义的复现标准。按可比次数复核复现比例，失败次数另报。若报告给出两次可比结果的集合大小 a、b 和交集 c，可核对 0≤c≤min(a,b) 及 Jaccard 值 c/(a+b−c)。分母为零时不赋一致性分数。

交付图表维度对照、参考版本差异和稳定性证据表。若参考版本变化、比较单位不明或只有一次结果，停止重复稳定性结论。保留论文原本的关联表述，避免将多次重复计算扩写为外部验证。

正例：同一参考版本下两次报告分别有 12 和 10 个集合，共有 8 个，交并比为 8/14≈0.571。图注写 0.57 可通过。

反例：活性表注明 600 个细胞来自 6 人，结果段却写为 600 名独立供体。样本维度应改为 6 人，即使矩阵确有 600 列。

依据：[Aibar 等，2017，SCENIC 原始论文](https://doi.org/10.1038/nmeth.4463)。
