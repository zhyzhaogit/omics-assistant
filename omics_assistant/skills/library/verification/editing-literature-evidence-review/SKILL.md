---
name: editing-literature-evidence-review
description: 核验公开基因编辑研究的发表记录、勘误关系和引文完整性。Gene editing publication history and corrections.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 公开论文标识、被引句、版本信息与更正公告，可离线审查已取得的文献，更新核验需出版方记录
aliases: 基因编辑文献,基因编辑论文,编辑研究,编辑论文勘误,编辑研究引用,编辑文献,发表版本,更正公告,gene editing paper,genome editing publication,editing literature,correction notice,publication history
---
# 历史研究资料核验

将待查句子限定为对公开研究的文献转述。按版本核验引文有没有遗漏更正、补充报告或撤稿信息，只处理出版记录、汇总表出处和报告完整性。

## 建立版本链

- 逐条记录题名、第一作者、年份、DOI 或 PMID、文献类型及检索日期。预印本、期刊论文、更正公告和重刊各占一行，按出版方或索引明确的关联链接连接。相似题名只作为查重线索。
- 确认公告涉及作者信息、特定图表、结论文字还是整篇论文。标出公告日期、受影响的位置和原引用采用的版本。关注声明、局部更正与整篇撤回分开标记。
- 对准备引用的每句话，检查原文是否交代样本范围、统计分母、限制及补充材料定位。保留“未报告”“附件无法获取”“已被更正”三类缺口。对于已撤回记录，只说明出版史并列出撤回公告。

## 交付与停止

交付按日期排序的版本表、每条引文的当前可核状态、缺失项和建议引用的版本。缺原始标识或公告正文时，停止判定某条结果是否受影响。离线材料没有覆盖更新日期时注明核查截至何日。

## 核验示例

- 正例（模拟公告）　编辑研究论文甲的更正公告只修订作者单位，引用记录采用订正署名，正文表号一致。该公告对表中数字无已知影响。
- 反例（模拟公告）　公告明确以新版表 2 替换旧表，引用仍沿用旧表分母且未提公告。该引文需按新版复核。

## 一手出处

[NLM 关于 PubMed 关联记录的官方说明](https://www.nlm.nih.gov/bsd/policy/errata.html)，包括 Errata、Retractions、Expression of Concern 与 Corrected and Republished Articles。[Crossref Crossmark](https://www.crossref.org/services/crossmark/) 提供出版方登记的更新信息。
