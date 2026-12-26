---
name: knowledge-graph-target-reasoning
description: 核对知识图谱关系的方向、上下文和原始引文。Knowledge graph edge provenance and citation audit.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: reference
requirements: 已导出的关系表、关系词典、文献标识和对应原文片段，离线可核读
aliases: 知识图谱,关系方向,边溯源,三元组,引文核查,证据链,knowledge graph,edge provenance,triple,predicate,source attribution
---
# 知识图谱证据追溯

为每条边保留主语 ID、谓词及词典版本、宾语 ID、方向、限定条件、来源库版本、原始文献号和证据位置。先按谓词与来源分层，再在层内按稳定边号排序，报告抽样间隔、起点和抽中条数。重点核对项另列，避免用定向抽查估计全库错误率。

## 逐条核对图里的关系

核读原文的主语、宾语、否定词、研究人群和陈述强度。按直接支持、仅相关、矛盾、无法追溯分类。区分文献原话、数据库转述与图上推断。对多跳路径逐边给出处，单独查是否存在直接支持首尾关系的原文。

交付边号到段落的核对表，列明检查总数、可核读数和每类数量。多个数据库共引同一原文时另报独立文献数。缺谓词释义或只有二手转引时保留未知，停止给整条路径背书。

## 核验示例

- 正例　两库各有一条相同方向的相关关系，都指向论文甲表 3。表内确有该相关性，登记支持边 2、独立论文 1。
- 反例　文献只写甲与乙相关，图中却标乙导致甲。标记为仅支持关联，因果方向缺证。

依据　[W3C PROV-DM 来源、派生与引文关系规范](https://www.w3.org/TR/prov-dm/)
