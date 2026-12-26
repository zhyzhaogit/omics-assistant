---
name: direction-of-effect-concordance
description: 两表对照翻转与效应符号一致率。Effect sign concordance after contrast alignment.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: analysis
requirements: 两份带唯一特征键和参照定义的效应表，使用 Python/pandas
aliases: 效应方向,方向一致率,符号一致,对照翻转,参照组,同向率,sign concordance,effect direction,contrast reversal,reference group,sign agreement,fold change direction,neutral effect,unmatched contrasts
---
# 比较两份结果的效应方向

取已有结果的特征键、结局、对比两端、效应尺度和估计精度。先确认两表描述同一结局及可比较人群。按键做全连接，单列仅左、仅右和重复记录。缺少参照或同一键对应多个未区分对比时，停止该键的符号判断。

## 统一参照后计数

1. 交换对照时，差值及对数比取相反数，正比值取倒数，区间端点随之反序。比值以 1 为中性，差值以 0 为中性。保留原值与变换列。若反转的是结局编码，需另核对应效应量的定义。
2. 使用未舍入值，按预定零值或中性区间规则标出中性项。缺失、非有限、非法比值、未匹配与中性项逐行给唯一主排除原因。报告两表同时有效且非中性的四格计数 ++、+−、−+、−−。一致率=(++ 与 −− 之和)/四格合计，分母为零则留空。
3. 交付转换明细、排除流转和四格表。显著性与符号一致分开汇报。仅独立且共享同一一致概率的观察可给精确二项区间。相关特征或选择性保留的列表限于描述。

正例：甲表为目标减参照 (2,−1,0,3)，乙表为参照减目标 (−4,2,1,1)。翻转乙表后第三项中性排除，++、+−、−+、−− 依次为 1、1、0、1，一致率 2/3。

反例：两表只写了正负号，乙表未注明比较顺序。即使翻转能提高一致率，也应停止并索取原对比。

出处：[DESeq2 的 contrast 定义](https://bioconductor.org/packages/release/bioc/vignettes/DESeq2/inst/doc/DESeq2.html)及[R stats · 精确二项区间](https://stat.ethz.ch/R-manual/R-devel/library/stats/html/binom.test.html)。
