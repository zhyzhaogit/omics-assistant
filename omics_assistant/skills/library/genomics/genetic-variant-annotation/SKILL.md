---
name: genetic-variant-annotation
description: 核查人类变异注释汇总的基因组版本、来源与未匹配率。Verify human variant annotation coverage, VEP release and assembly.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: reference
requirements: 人类注释报告、组装版本、来源版本、去重后的条目状态计数，离线核读
aliases: 变异注释,人类变异,基因组版本,转录本注释,未注释,注释覆盖率,VEP,Ensembl,GRCh37,GRCh38,variant annotation,transcript consequences,assembly mismatch,unmatched variants
---
# 人类变异注释汇总的版本与覆盖

对每份既有报告登记人类参考组装及补丁版本、软件与缓存发行号、注释来源、转录本集合、统计日期。保留报告声明的计数单位，如输入记录、独立变异、等位条目或转录本后果。仅审核去标识化的计数和版本记录。

## 追踪未匹配的去向

按组装和来源拆表。先核验去重后的输入总数是否等于成功匹配、确认未匹配和处理失败三类之和。对明确完成的条目，以成功与未匹配之和为分母报告检索覆盖；对全体输入另报成功比例。注明没有数据库标识、缺少某一属性、完全无注释的差别。同一条目可能对应多份转录本说明，展开行数单列。

交付版本来源表、按原因分层的未匹配计数和覆盖分母。未给组装或混有 GRCh37 与 GRCh38 且无法拆分时，停止合并。来源版本不明则保留原报数，暂停跨版本差异解释。注释缺失本身不支持任何临床性质判断。

正例：同版汇总中 100 条去重输入，成功 81、未匹配 9、失败 10。已完成条目的覆盖率为 90%，全体输入成功率为 81%。

反例：两个表分别标注 GRCh37、GRCh38，仅凭相同的数字位置合并并宣称新增 5 个匹配。缺少跨版本对应证据，新增数无法核实。

依据：[Ensembl VEP 官方说明，参考版本和多转录本输出](https://www.ensembl.org/help/articles/vep-other-information)。
