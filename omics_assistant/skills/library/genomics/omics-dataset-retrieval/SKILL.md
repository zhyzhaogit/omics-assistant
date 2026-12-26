---
name: omics-dataset-retrieval
description: 复核公共组学数据集访问号、样本覆盖、分页和下载回执。Check GEO accession metadata and download completeness.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: reference
requirements: 公开记录快照、分页响应、条款和下载清单，可用固定回复离线核验，实时状态需可访问来源
aliases: 数据集检索,公共数据集,访问号,样本清单,分页截断,下载完整性,下载状态,数据条款,GEO,GSE,GSM,dataset accession,series metadata,pagination,download receipt,sample manifest
---
# 从访问号核对公开数据记录

以论文中的数据库名和完整访问号为起点，对照公开记录快照的标题、原始作者、关联论文、更新时间及复用条款。保留版本和访问日期。GEO 中 GSE 标识系列，GSM 标识样本记录。同一人可对应多条记录，样本数与受试者数分列。若会话只有论文截图或缓存，注明所核实的是该快照。

## 识别看似完整的响应

核对同一查询下的声明总数、各页返回条数、去重后的访问号数、末页标志和重复项。确认总数统计对象与列表层级一致。即使请求成功，若下一页标志尚在、响应截断、页码重复或去重数不足，标为部分返回。父系列和子系列的重叠不能直接相加。

逐文件区分列入清单、已取得、字节数吻合、摘要吻合。只在现成回执和实际文件证据支持时填写对应状态。缺摘要时注明无法验证内容一致性。交付来源与署名表、样本覆盖差异和下载状态表。访问受限或条款缺失时保留限制并停止复用许可判断。没有实时访问证据时不声称已联网获取。

正例：固定响应声明有 5 条样本，两页分别返回编号 1、2、3 和 3、4、5，末页明确结束。去重后 5 条，重复 1 条，样本清单完整。下载状态仍按文件回执填写。

反例：同样声明 5 条，只有首批 3 条并带下一页标志。即使状态码为 200，覆盖率也只有 60%，缺少 2 条，不能标整批下载完成。

依据：[NCBI GEO 记录层级](https://www.ncbi.nlm.nih.gov/geo/info/overview.html)及[官方引用与署名说明](https://www.ncbi.nlm.nih.gov/geo/info/linking.html)。
