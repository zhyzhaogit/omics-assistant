---
name: published-tree-figure-review
description: 核对已发表系统发育树图的末端标签、来源、分支支持度和图例。Review published phylogenetic tree figures and support labels.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 已发表树图、可读图例、补充标签对照与引用记录，离线文献核读
aliases: 系统发育树,进化树,树图,分支支持度,节点支持率,末端标签,自举支持率,phylogenetic tree,tree figure,tip labels,branch support,bootstrap support,posterior probability,scale bar
---
# 已发表树图的图文一致性

记录论文版本、图号、面板和补充表编号。核对可见末端标签、缩写表、来源记录和图例中的折叠标记。先数可见图形单元，再按图注明确给出的折叠数量核对代表的记录总数。别名重复、无法辨认和无来源的标签各自列出。只评价已发表材料能够支持的描述。

## 分支上的数字表示什么

先读图例对支持度类型、取值尺度、双数字顺序、显示阈值和重复总数的定义。若提供自举计数，以该分支出现次数除以有效重复数核对百分数。后验概率沿用论文定义。树枝长度按比例尺解释，缺时间单位时无法从长度读取年代。没有显示数字的分支可能受阈值或版式限制，记为未展示。

交付面板级标签与出处对照、折叠计数复核和逐条支持度勘误。图例缺失、标签遮挡或双数字次序不详时，停止给该分支指定数值含义，报告需补的原图或补充表位置。

正例：图中有 7 个单独末端，另有 1 个明确代表 4 条记录的折叠单元，共代表 11 条。某分支在 200 次有效自举中出现 180 次，标注 90% 一致。

反例：图例写明斜线前后依次为自举百分数和后验概率。标记 80/0.97 被正文解释为“97% 的自举重复支持”，应更正为 80%。

依据：[Felsenstein，1985，系统发育树自举支持度](https://doi.org/10.1111/j.1558-5646.1985.tb00420.x)。
