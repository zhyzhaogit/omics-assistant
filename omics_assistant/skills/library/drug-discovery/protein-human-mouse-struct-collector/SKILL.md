---
name: protein-human-mouse-struct-collector
description: 整理人和小鼠已发表结构的物种归属及访问号。Human and mouse structure index, UniProt and SIFTS cross-references.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: reference
requirements: 已发表条目索引、来源物种、链与 UniProt 映射版本，离线元数据表
aliases: 人鼠结构,人和小鼠,物种归属,来源物种,结构索引,链映射,人鼠对照,human mouse structures,UniProt accession,SIFTS,taxonomy ID,chain mapping
---
# 人鼠结构资料索引

输入限于已发表条目的索引与论文资料。保留 PDB ID、实体、链标签命名体系、来源物种及分类号、UniProt 访问号和异构体后缀、映射发布日期、论文号。人和小鼠的来源分类号分别核对 9606 和 10090。把表达宿主与原始来源分栏。

## 逐实体核对人和小鼠的结构索引

按条目、实体和链查已有 SIFTS 交叉引用，再核对 UniProt 记录的物种和历史访问号。一个条目可含多种来源，一个实体也可有多个链实例。多对多或分段映射保留所有原注释。分别统计条目、实体和访问号，物种分组之间允许条目重叠。

交付两物种索引、共有条目数和无法归属的映射清单。仅见同名简称、宿主记录或物种冲突时暂停配对。跨物种对应关系须有独立来源。

## 核验示例

- 正例　同一条目中两个实体分别映射到已核实的人和鼠访问号。两组各有 1 条记录，合计唯一条目 1 个。
- 反例　来源分类号 9606，宿主栏写小鼠。按宿主计入鼠来源会错分，应归入人来源并保留宿主信息。

依据　[PDBe SIFTS 交叉引用](https://www.ebi.ac.uk/pdbe/docs/sifts/) · [RCSB 实体与链标识](https://www.rcsb.org/docs/general-help/identifiers-in-pdb)
