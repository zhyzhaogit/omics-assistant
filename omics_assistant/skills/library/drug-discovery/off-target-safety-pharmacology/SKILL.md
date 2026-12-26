---
name: off-target-safety-pharmacology
description: 审查已发表脱靶与安全药理证据的类别、可比性和空白。Off-target safety pharmacology evidence and coverage.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 报告目录、结果汇总与原文出处，离线文献和表格阅读环境
aliases: 脱靶证据,安全药理,次级药理,非预期作用,安全性资料,未测项目,off-target,safety pharmacology,secondary pharmacology,evidence gaps,not assessed
---
# 安全药理资料中的已测项目与证据缺口

先核对资料包范围、版本日期、研究编号及每份结果对应的原表。把原作者列出的研究类型、观察终点、统计口径和资料层级并排记录。单列次级药理资料、安全药理功能性观察、临床报告及计算预测，避免将不同层级的发现混成同一频率。

## 核定每个项目的证据状态

每个研究与终点组合保留一行。区分有可解释结果、已评估但结果不确定、明确未评估和原文未提及。对作者写作“未观察到”的条目核查可评价数、对照定义、观察范围和不确定性。摘要空白只能归为信息不足。若同一研究被综述和监管摘要多次转述，保留引用链及一份原始结果。

比较两份资料时核对观察层级、结局定义、观察窗口和单位。先列共同可比项，再列各自独有项。对于同项方向不同的报告，保留双方估计和区间，检查差异能否由口径解释。

交付来源矩阵、共同覆盖率和待查项目表。未给预定项目清单时停止计算覆盖率。只有预测或缺失值时停止作出实测安全结论。

正例：原目录列 12 项，8 项结果明确、1 项评估后仍不确定、2 项明确未评估、1 项未提及。可确认已评估 9/12，可解释结果为 8/12。

反例：某项只有预测摘要和一份转述同一预测的综述。将它们计为两项独立实测阴性，证据类型与独立性均错误。

分类依据：[ICH S7A，FDA 发布的安全药理术语与范围，§1.5](https://www.fda.gov/regulatory-information/search-fda-guidance-documents/s7a-safety-pharmacology-studies-human-pharmaceuticals)。
