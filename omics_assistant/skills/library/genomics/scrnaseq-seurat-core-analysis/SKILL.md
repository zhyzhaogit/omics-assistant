---
name: scrnaseq-seurat-core-analysis
description: 核查 R 环境与 Seurat 对象报告中的细胞保留数、分层及身份分组。Seurat assay, layer and identity counts.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: analysis
requirements: 已导出的对象与分组计数、过滤阶段记录、原会话版本信息，环境复核需可用的项目 R 执行器
aliases: Seurat对象,R单细胞,细胞保留率,身份分组,活动分组,对象细胞数,默认测定层,SeuratObject,Seurat,Idents,assay layers,cell retention,R session,active identities,单细胞分群,细胞分群,分群,分簇,单细胞聚类,细胞簇,细胞标志,Seurat clusters,R single cell,cell clusters,cluster identities,cluster the cells
---
# R 单细胞统计

## 两份环境记录

从原报告提取 R、Seurat、SeuratObject 版本和统计日期。若获准核对当前环境，在项目 R 执行器中读取 R.version.string 与 sessionInfo()，分别用 requireNamespace 检查包是否可加载，成功后读取 packageVersion。列表中未附加某包，仍需检查其可加载性。记录实际版本、缺包或加载错误，区别于原报告版本。执行器不可用时写明“当前 R 环境未核验”。

## 保留数与分组

对应同一对象快照，标明全对象、默认 assay 和具体 layer 各自的统计范围。核对过滤前后是否使用同一范围，保留率为过滤后除以过滤前，起始数为零时记缺失。查 Idents 对应的是聚类标签、样本号还是已确认的研究组别。按原分组汇总保留数并单列未知身份，互斥组的和应与该范围的总数一致。多层有重叠时使用报告中的去重总数。

交付环境对照和分组流失表。缺包时可核算导出数字并注明“仅表格复核”；身份来源不清时停止组间解释，不能把簇编号当作研究分组。

**正例** 同一 RNA 范围过滤前 1,000，过滤后 800。已核对的两组各 450、330，未知 20，合计 800，保留率 80%。若执行器报告缺 Seurat，表内算术成立，包级复验仍待完成。

**反例** 全对象 1,000，默认 assay 800，二者来自同一时点。缺少过滤前记录，不能据此报告损失 20%。

方法依据：[Seurat 团队的对象、层与身份定义](https://satijalab.org/seurat/articles/essential_commands.html)及[R 官方会话记录说明](https://stat.ethz.ch/R-manual/R-devel/library/utils/html/sessionInfo.html)。
