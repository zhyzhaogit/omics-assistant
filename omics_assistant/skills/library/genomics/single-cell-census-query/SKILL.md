---
name: single-cell-census-query
description: 复核固定 CELLxGENE Census 查询的版本、组织口径、细胞数和供体覆盖。Census release and donor counts.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: reference
requirements: 带确切发布号、固定筛选条件和分层计数的公共查询导出，可离线核对版本说明
aliases: 单细胞普查,公共细胞图谱,固定查询,组织筛选,主记录,重复收录,图谱供体,CELLxGENE,Census,primary data,is_primary_data,tissue_general,census release,unique cells
---
# 单细胞公共汇总查询

## 固定查询口径

以既有导出和查询记录为准，登记解析后的 Census 构建日期、物种、数据集范围、组织字段与本体编号、其他筛选条件和去重规则。stable 等动态别名要有对应日期。核对 tissue 的具体部位与 tissue_general 的大类，注明是否含多个子部位。区分导出日期和数据版本。

## 检查细胞与供体两套分母

把命中行数、主记录数和组织分层小计并列。若原查询采用 is_primary_data，核查去重前后差值；不同组织行有重叠时不能直接相加。按资料中声明的供体标识作用域核对已知供体数、供体未知的细胞数和跨组织重叠数。同一人可覆盖多个组织，跨数据集缺统一识别依据时报告分数据集计数。

交付可追溯的查询条件、分层计数和缺失注释表。缺固定版本时记录“无法复现该次查询”；缺主记录标记或供体交集时分别暂停去重细胞数或全局人数结论。离线摘要复核须注明资料日期。

**正例** 某固定构建中命中 130 行，主记录 110 条，互斥组织甲乙分别 70、40 条。两组织已知供体各 5、4 人，同一标识域中重合 2 人，合计 7 人，去除非主记录 20 条。

**反例** 两张表只有“stable”和导出日期，两次命中量差 100。构建号和组织字段均缺失，不能将变化归因为新增了 100 个细胞。

方法依据：[CELLxGENE Census 发布记录](https://chanzuckerberg.github.io/cellxgene-census/cellxgene_census_docsite_data_release_info.html)及[官方字段与主记录说明](https://chanzuckerberg.github.io/cellxgene-census/r/articles/comp_bio_census_info.html)。
