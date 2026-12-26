---
name: immune-repertoire-airr
description: 核对 AIRR 免疫组库汇总中的样本覆盖、克隆频率总和与缺失率。Audit repertoire counts and clone frequency totals.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: analysis
requirements: 仅需匿名样本清单、组库汇总、计数单位及频率分母，可离线统计
aliases: 免疫组库,克隆频率,克隆占比,克隆计数,组库汇总,样本缺失率,AIRR,immune repertoire,clonotype frequency,clone counts,repertoire totals,missing samples
---
# 免疫组库汇总的完整性

限匿名汇总表。按报告说明区分受试者、样本、组库和组库组，核对统计版本和去重规则。记录 clone_count 的具体单位以及频率分母。不同计数单位的汇总分开报告。若同一样本有多份处理结果，应按版本列示，避免重复计入样本总数。

## 两类缺失与频率守恒

用预期样本数减去已匹配的唯一预期样本数，得到整份缺报数。额外样本单列。以已提交的有效样本为分母另报关键字段缺失率。逐组库检查完整组成的各项频率是否有限且处于 0 至 1，百分数先换成同一单位。按作者给出的显示精度核对合计。对只列前若干项的表，报告已列份额和未列份额，保留原分母。

交付样本对账表及每份组库的频率合计、未列份额、缺失字段和分母说明。完整表含空值时暂停守恒判定。分母为零、计数单位混合或样本与组库无法对应时，停止跨样本汇总。

正例：预期 12 个样本，收到其中 10 个，2 个缺报，缺报率 16.7%。收到的样本中 1 个缺统计单位，字段缺失率 10%。某完整组库计数 50、30、20，总数 100，频率之和为 1。

反例：仅展示前三项，原表频率为 0.35、0.20、0.15，合计 0.70。将余下 0.30 判为样本缺失，混淆了未展示份额与缺报样本。

依据：[AIRR Community，Clone Schema 的计数与身份字段](https://docs.airr-community.org/en/stable/datarep/clone.html)及[组库元数据规范](https://docs.airr-community.org/en/stable/datarep/metadata.html)。
