---
name: heart-conference-monitor
description: 追踪心血管会议摘要到正式论文的发表状态。Cardiology conference abstracts, late-breaking presentations and full publications.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: reference
requirements: 会议名称、年份、截点、议程或摘要集及论文索引，离线文献表
aliases: 心血管会议,心脏病学年会,心脏大会,摘要增刊,大会报告,会议追踪,ESC大会,AHA年会,ACC年会,cardiology congress,heart conference,late breaking,conference abstract,full paper
---
# 心血管会议资料追踪

锁定会议全称、届次、举办时区、核对截止日与已覆盖的资料类型。分列报告日期、增刊上线日、论文首次上线日。会议年份和摘要编号联合定位记录，再核对题目、作者、登记号和报告场次。摘要有 DOI 或出现在期刊增刊中，仍须查清文献类型。

## 按截止日期还原会议证据状态

先合并议程页面、海报和增刊中的同一摘要，再判断与正式论文的关系。核实主终点、样本范围和数据截止日，区分同批结果、延长随访及独立亚组。报告变化时并列两次分母、估计和区间。新闻稿只作为查找线索。

交付截至指定日期的会议清单，列独立摘要数、已匹配全文数、待核项及截止日后更新。资料缺页时限定覆盖范围。仅凭作者和题名相似时保留候选链接，暂停自动合并和发表率计算。

## 核验示例

- 正例　同一届同编号记录见于议程和增刊，9 月报告，论文 11 月首次上线。截至 10 月底计 1 项会议摘要，已出全文 0 项。
- 反例　某摘要有期刊 DOI，但出版类型明确写着 Abstract Supplement。把它计入完整论文会高估发表率。

依据　[European Heart Journal 的 ESC 2024 摘要增刊目录](https://academic.oup.com/eurheartj/issue/45/Supplement_1?page=13) · [增刊单篇记录示例](https://doi.org/10.1093/eurheartj/ehae666.2306)
