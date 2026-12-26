---
name: binding-affinity-ml-model
description: 审阅已有结合亲和力预测表的量纲、双侧留出与偏差。Binding affinity prediction, Kd units and pair holdout.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: review
requirements: 匿名分组亲和力预测摘要、量纲及训练交集表，支持对数和平方根的表格环境
aliases: 亲和力预测,结合常数,留出配对,双侧留出,亲和力单位,亲和力误差,binding affinity,Kd,pKd,pair split,cold target,affinity RMSE,配对泛化,结合预测,unseen partners,binding benchmark,cold start
---
# 结合亲和力预测报告的量纲与留出组

以既有匿名评测汇总为限。先取终点名、单位、数值变换、观测与预测的配对数，以及两侧实体分别与训练集重叠的统计。Kd、Ki 和 IC50 分栏。范围值和带不等号的测量单列，保留原限定符。

## 核对误差对应的尺度

按文中定义核对 pKd=−log₁₀(Kd 以 mol/L 表示的数值)。仅对严格正且单位明确的确切值核对变换。原始尺度的均值经对数变换通常不同于逐项对数的均值。只有原尺度汇总时停止推算对数误差。

按双方都见过但配对新、仅一侧新、双方均新分层，单列完全重复配对。确认每层有效数与报告分母相符。若有同尺度残差和、绝对残差和、平方残差和，分别除以配对数得到偏差、MAE、MSE，RMSE 再对 MSE 开平方。明确残差符号。相关系数无法揭示所有系统性偏移。

交付量纲核对表、留出层计数及误差复算表。缺少两侧交集或混用终点时停止泛化比较，注明哪些统计仍可复核。

正例：已发表的换算例中 100 nM 等于 10⁻⁷ mol/L，pKd 为 7。同尺度一组 4 对的平方残差和为 1，RMSE 应为 0.5。

反例：20 对均为新配对，但两侧编号全部分别出现在训练集中。将其标为双方均未见的独立验证，应改为仅配对留出。

方法依据：[Pahikkala 等，2015，配对预测的评测情境](https://doi.org/10.1093/bib/bbu010)。
