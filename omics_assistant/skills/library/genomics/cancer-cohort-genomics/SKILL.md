---
name: cancer-cohort-genomics
description: 肿瘤队列患者级频率与覆盖核验。Cancer cohort prevalence and case coverage.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: analysis
requirements: 去标识病例名册、样本归属表和逐项可评估状态，使用 Python/pandas
aliases: 肿瘤队列,患者分母,病例覆盖,样本归属,患者去重,分子事件频率,TCGA,cancer cohort,case coverage,patient prevalence,tumor samples,癌症登记,肿瘤病例,case registry,alteration frequency,alteration rate,肿瘤样本,突变覆盖,原发灶,转移灶,mutation data,mutation prevalence,primary tumor,metastatic specimens,patient-level mutations
---
# 肿瘤队列的患者分母

以去标识的入组名册为起点，核对项目、数据版本、观察窗口与纳入条件。逐项取得患者键、样本键、覆盖标志及已报告的阳性、阴性或未知状态。先查项目给出的映射，保留层级，禁止凭固定长度截取通用 ID。

## 从样本回到病例

- 左连接名册，分别列出无样本病例、名册外样本、归属冲突和每人样本数。一个样本对应多人时暂停受影响的统计。检查随访和不同样本类型是否符合相同窗口。
- 明确统计目标。若原定义为窗口内任一可评估样本阳性，同一人最多计一次，至少一个可判读样本才进入该项分母。另列仅部分样本可判读的人数。若要求指定索引样本，按预设规则选取并记录排除原因。只有阳性清单时停止计算频率，索取覆盖记录。
- 交付逐项病例流转表与频率表，列入组人数、有效人数、阳性人数、未知人数及阳性比例。核对有效加未知等于符合纳入条件的人数。分母为零时留空，并说明多样本患者有更多被观察机会。

正例：名册甲乙丙，甲两份均阳性，乙一份阴性，丙无记录。按任一阳性口径，覆盖 2/3，阳性 1/2，未知 1 人。

反例：只保留甲的两条阳性记录，无法证明乙和丙是否接受评估，拒绝给出 1/3 的频率。

出处：[NCI GDC · TCGA 患者、样本与分装层级](https://docs.gdc.cancer.gov/Encyclopedia/pages/TCGA_Barcode/)。
