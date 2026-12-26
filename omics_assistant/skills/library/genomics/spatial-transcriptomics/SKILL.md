---
name: spatial-transcriptomics
description: 检查空间表达汇总中切片、坐标系及观测点匹配。Spatial transcriptomics spot and coordinate reconciliation.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: analysis
requirements: 按切片导出的点位计数、双向匹配和重复统计、坐标单位与组织掩码说明，离线表格环境
aliases: 空间转录组,切片混用,点位重复,坐标对齐,阵列坐标,像素坐标,组织掩码,空间点位,Visium,spatial spots,slide coordinates,spot barcode,tissue positions,pixel scale
---
# 空间表达统计

## 先界定一张坐标表的范围

逐切片记录捕获区、分辨率、点位或网格单位、组织内筛选及图像尺度。阵列行列和全分辨率像素行列分别核对；图像行对应纵向，列对应横向。缩略图应有对应缩放系数。不同切片允许使用相同的局部坐标，比较时先限定切片与捕获区。

## 一一对应检查

从已生成的连接摘要取观测数 O、同口径坐标数 C、两侧唯一匹配数 M。先核查复合键的重复数和一对多数，再核对 O−M、C−M 与两侧未匹配清单总数。组织外点位先按掩码单列。对于规则网格，比较同片同分辨率的未舍入坐标碰撞数，避免把缩略图取整导致的重合当作原始重复。

交付逐片覆盖表、冲突类型和坐标单位说明。若只有两侧总数、缺少双向匹配证据，停在数量核对；同键对应多个坐标或不同切片混用时暂停空间解释。

**正例** 一片有 120 个坐标，20 个标为组织外。观测表限定组织内 100 点，复合键均唯一且匹配 100，组织内两侧残差均为零，另列 20 个组织外点。

**反例** 两片各有 50 个条码，条码集合完全相同。忽略片号后按条码连接得到 200 行，超过 100 个观测，判为跨片多对多连接。

方法依据：[10x Genomics，Space Ranger 空间位置与缩放字段](https://www.10xgenomics.com/support/software/space-ranger/latest/analysis/outputs/spatial-outputs)。
