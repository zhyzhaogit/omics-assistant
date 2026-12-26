---
name: binding-study-citation-review
description: 追查结合研究引文所指的原论文、图版与图注，判断转述能否成立。Binding claim citation and figure provenance.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 已发表的结合研究引文、原文图版及图注，离线可审阅，更新状态需出版社记录
aliases: 结合研究,结合证据,结合论文,结合结论,结合图注,结合文献,相互作用引文,原图溯源,binding claim,binding figure,binding citation,binding paper,interaction evidence,figure panel
---
# 结合研究证据审阅

把需要核对的句子拆为“谁报告了什么、在何种材料范围内、作者称其为观察还是解释”。只追查公开论文本身是否支持该句，不推演新的结合对象或研究方案。

## 沿引文回到图版

1. 记录转述所在页和参考文献序号。若引到综述，继续定位综述对应的原始论文。将原始 DOI、版本、图号、子图字母和补充材料编号连成可复查的路径。
2. 逐词比对图注中的对象代号、指标名称和比较对象。核实面板是概念示意、转引图还是作者报告的观察。对再版时重新编号的图，用图注内容与原文交叉确认。
3. 将“作者提出可能存在结合”“图中报告了结合观察”“其他研究独立确认”分开判定。相同数据的重绘只保留一条原始证据。图中缺少精确读数时保留原文的定性表达。

## 交付与停止

给出引文路径、关键图注的简述、证据类型和可替换的准确句子。原图不可见、子图标识冲突或更正涉及对应面板时，暂停对该句的确认，列明缺失版本。

## 核验示例

- 正例（模拟引文）　综述第 8 条指向论文甲图 2B，图注明确记录对象甲与乙的结合观察。转述限于“该文报告过这一观察”，有直接出处。
- 反例（模拟引文）　所引图 2A 标作假说示意，另无结果图表。将其转述为“已独立证实结合”超出图注。

## 一手出处

[NLM 官方关联引文说明](https://www.nlm.nih.gov/bsd/policy/errata.html) 用于追踪图表勘误与更正重刊。[Crossref Crossmark](https://www.crossref.org/services/crossmark/) 用于查出版方登记的更新。
