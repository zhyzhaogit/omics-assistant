---
name: elastic-net-biomarker-panel
description: 既有弹性网面板的独立验证与泄漏审查。Elastic Net panel validation and leakage audit.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: analysis
requirements: 去标识受试者拆分清单、冻结模型记录、真实结局与已有预测，使用 Python/pandas
aliases: 弹性网,稀疏模型,标志物面板,验证误差,数据泄漏,受试者划分,外部验证,elastic net,biomarker panel,grouped cross-validation,data leakage,external validation,稀疏回归,外院验证,预测误差,sparse regression,prediction error
---
# 复核既有弹性网模型的验证结果

检查模型版本、预测时点、结局单位、样本与受试者对应、中心、重复轮次、外层折及已保存的预测。核实正则强度和 L1/L2 混合参数采用的软件定义。仅凭系数表无法恢复独立验证误差，需补充真实值和样本外预测。

## 审查验证边界

1. 在每次外层划分内，求训练与验证受试者集合的交集，核对同人多次随访及跨中心重复。逐折检查缺失填补、缩放、特征筛选和调参的拟合样本范围。若使用了验证信息，标记受污染的折并停止将其作为无偏验证证据。
2. 区分外层折外预测与冻结后独立队列预测。核对外部数据是否参与过选模或阈值调整。按原定受试者权重评估，禁止把重复轮次当成新受试者。
3. 连续结局按残差 e=预测−实测汇总平均偏差、MAE=mean(|e|)、RMSE=√mean(e²)。二分类概率核对阳性定义与 [0,1] 范围，报告 Brier 均方误差和事件比例。交付各折与外部队列分别的有效人数、缺失原因、指标、基准结果及泄漏核对表。

正例：两名独立外部受试者实测 (2,6)，预测 (3,4)，偏差 −0.5，MAE=1.5，RMSE≈1.5811。

反例：同一人基线在训练折、随访在验证折，样本 ID 虽不同，按人求交仍有 1 人重叠，该折不能证明对新患者的表现。

出处：scikit-learn [分组拆分](https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.GroupKFold.html)与[数据泄漏](https://scikit-learn.org/stable/common_pitfalls.html)。
