---
name: human-variant-output-review
description: 复核人类变异结果摘要的样本覆盖、组装版本与基因型缺失率。Human variant QC and genotype missingness.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 脱敏样本清单、既有变异质控汇总、参考组装与可评价分母说明，离线表格环境
aliases: 变异报告,variant QC,genotype summary,VCF sample manifest,人类变异,基因型缺失,参考组装,变异质控,样本漏列,位点缺失率,部分缺失,VCF,genotype missingness,call rate,human variants,assembly mismatch,no-call
---
# 人类变异结果质控

## 先统一计数单位

核对已生成的结果表摘要与脱敏样本清单，记录预期人数、唯一结果列数、重复列数和双方未匹配数。分别记录文件格式版本、参考组装及补丁版本、位点范围和过滤状态。核查统计单位是记录、去重位点、样本与位点的组合还是等位基因。多等位记录拆分前后的总行数不能直接替代位点数。

## 缺失口径

对照原报告定义列出可评价数、完整记录数、部分缺失数、完全缺失数和结构性不适用数。按预先声明的规则处理部分缺失，明确不适用项是否已从分母剔除。仅在样本和位点汇总覆盖相同可评价集合时比较两种缺失合计。总缺失率用缺失合计除以可评价合计，按人简单平均另行命名。未报告的位点不能当成已知参考型。

交付样本对应摘要、版本差异和分母复算表。若组装不同或样本来源不明，停止跨表合并；缺部分缺失规则时保留分项数。结论限于数据完整性。

**正例** 脱敏清单两人均唯一对应，同一组装，部分缺失按缺失计。甲 100 项中完全缺失 2、部分缺失 1，乙 50 项中完全缺失 3、部分缺失 0。合计 6/150=4%，按人平均为 4.5%。

**反例** 两表均标明 VCF 4.3，组装栏分别为 GRCh37 和 GRCh38。格式相同无法证明位置可直接对应，暂停合并两表的按位点缺失统计。

方法依据：[GA4GH，VCF 4.5 规范中的参考信息、样本字段与缺失表示](https://samtools.github.io/hts-specs/VCFv4.5.pdf)。
