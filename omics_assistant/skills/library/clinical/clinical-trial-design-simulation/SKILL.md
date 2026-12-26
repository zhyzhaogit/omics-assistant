---
name: clinical-trial-design-simulation
description: 临床试验模拟结果复算，检查功效、拒绝率与蒙特卡洛误差。Trial simulation, empirical power and Monte Carlo SE.
license: Apache-2.0
version: 1.0.0
test_status: offline-catalog-tested
provenance: Omics Assistant original
scope: analysis
requirements: 情景假设、判定规则、重复数与种子记录，精确重放需相同版本的随机数环境
aliases: 试验模拟,模拟功效,统计把握度,随机种子,模拟次数,拒绝率,蒙特卡洛误差,trial simulation,power,MCSE,simulation replicates,type I error,把握度,模拟收敛,模拟失败,simulation seed,random seed,rejection rate,empirical rejection,rejection count,Monte Carlo replicates
---
# 试验模拟的成功比例与随机误差

先从既有报告摘录每个情景的真值、统计判据、预定重复数、随机数生成器和种子。读取按情景汇总的成功、未成功、计算失败和未运行次数。若有重复编号清单，检查重试是否覆盖了原编号，防止一次成功被计两遍。独立单位是一次完整模拟。

## 复算与解释

核对四类次数之和与计划数。令 R 为有判定的次数，K 为其中成功次数。报告条件比例 p=K/R 和独立重复下的 MCSE=√[p(1−p)/R]。另列失败占比。若原文规定失败计作未成功，另按该口径重算并写出分母。零假设成立时的拒绝率估计一类错误率，指定备择情景下才解释为功效。

重放时固定生成器版本、种子、抽取顺序及判定边界，逐情景比对 K。不同随机流的结果可比较模拟误差，同一随机流的差异应先查计算过程。p 为 0 或 1 时给出二项区间，避免把代入公式所得的零解读成确定性。

交付情景表，列出假设、计划数、有效数、失败数、K、比例、MCSE、重放差异。R=0 时停止估计。缺少随机流说明时仅复核计数，标记精确重放待补。

正例：用 CPython 3.11 的 random.Random(17) 连续取 1000 次 random()，每次小于 0.30 算成功。应得到 306 次，比例 0.306，MCSE 约 0.01457。

反例：计划 100 次，10 次失败，72 次成功，18 次未成功。若报告称有效重复中的成功率为 72%，应退回更正为 72/90=80%。

方法依据：[Morris、White 与 Crowther，2019，模拟研究与蒙特卡洛标准误](https://doi.org/10.1002/sim.8086)。
