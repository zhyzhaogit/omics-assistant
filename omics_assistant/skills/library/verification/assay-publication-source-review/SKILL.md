---
name: assay-publication-source-review
description: 辨认检测论文的原始出处、研究范围与诊断声明边界。Assay publication scope and diagnostic accuracy citations.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 公开检测论文、引用句、研究人群和结果出处，需可见正文或附录，可离线核对
aliases: 检测论文,检测文献,检测方法文献,检测研究,诊断准确性,适用范围,参考标准,文献出处,assay publication,diagnostic accuracy,assay citation,intended use,diagnostic study
---
# 文献记录审阅

先确定请求核查的是哪一句已发表的检测研究结论。摘录作者、年份、DOI、发表类型和被引位置，查明该句引用的是方法介绍、原始准确性研究还是另一篇转述。

## 界定原文回答的问题

- 从原论文提取研究场景、参与者来源、作者声明的预期用途、目标结局与采用的参考标准。区分资料来自既定样本集还是实际目标人群。仅记录报告范围。
- 将“有可判读结果的比例”“与另一记录相符的比例”“相对于参考标准的准确性”分别定位到表列。若论文只报告一致率，不能据此补出针对某结局的灵敏度或特异度。
- 核对未判定和缺失结局在主表与附表中的处理，注明入选限制和未获验证的记录。查到同名会议摘要和期刊全文时，按来源分别记录分母及截止时间。

## 交付与停止

返回「文献版本｜被引句｜原表列义｜适用场景｜原文能支持的最窄说法」。原文仅有摘要或参考标准不可辨认时，停止对准确性的确认，说明需查看的原表和脚注。

## 核验示例

- 正例（模拟文献）　正文称 90 份历史记录中 81 份与另一记录一致。转述为“该资料集中一致率为 90%”，保留了指标和场景。
- 反例（模拟文献）　原表只列 81/90 的总体一致数，却被引作“人群筛查灵敏度 90%”。表中缺少参考标准阳性分母。

## 一手出处

[Bossuyt 等，STARD 2015 原始声明](https://www.bmj.com/content/351/bmj.h5527) 及 [STARD 官方说明论文](https://bmjopen.bmj.com/content/6/11/e012799)，用于审阅诊断准确性报告的适用性与资料来源。
