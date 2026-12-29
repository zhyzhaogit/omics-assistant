# 12 道表格题对照实验 · Table benchmark

[两题预实验 / v3.2.0 pilot](benchmark-v3.2.0.md) · [题目、输入、参考值和评分器](../scripts/benchmark_cases.py) · [逐题输出与用量](benchmark-tables.json)

候选工作台在 12 题上消耗 **94,120 tokens，比 v3.2.0 低 31.6%**。两版各答对 11 题，错题发生了变化。生成 Python 后执行同样答对 11 题，用量为候选工作台的约十分之一。

The candidate used **31.6% fewer tokens** across 12 tasks. Both workbench versions passed 11 CSV checks out of 12, with different failures. Single-call Python matched that score at roughly one tenth of the candidate's token usage. These development cases were sampled once per configuration.

| 方式 / Method | CSV 正确 | 模型调用 | 工具调用 | 输入 tokens | 输出 tokens | 合计 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 直接回答 / Direct | 10/12 | 12 | — | 2,318 | 5,675 | 7,993 |
| 生成并执行 Python / Generated Python | 11/12 | 12 | — | 2,426 | 6,899 | 9,325 |
| 原工作台 / v3.2.0 | 11/12 | 40 | 28 | 128,174 | 9,516 | 137,690 |
| 候选工作台 / Candidate | 11/12 | 29 | 17 | 79,276 | 14,844 | 94,120 |

候选版精简了系统提示中重复的参数说明，普通表格任务可用一次调用完成输入检查、计算、保存及复核。输入用量下降 38.1%，输出用量上升。9 题总用量下降，线性拟合、归一化对比和多重检验校正三题用量上升。

## 如何解释这些数字

- 同一模型配置 `gpt-6.2-sol`，温度 0.2。每题用相同英文题干和合成 CSV，分别直接返回 CSV、生成标准库 Python 并执行、通过工作台交付。工作台额外对照 v3.2.0 与本分支候选实现。每个版本每题仅采样一次，工作台可以在同一次运行中自行纠错。
- 两个单轮组在消息里收到 CSV 原文和各自的[格式要求](../scripts/benchmark_collect.py)。工作台收到上传文件，需要调用工具读取。模型调用预算和执行环境有差异。用量取模型报告的输入与输出，包含失败题。并发运行期间的延迟和硬件费用未作比较。
- 对所有方式使用相同 CSV 评分器。完整表头、行数、标识符、数值、题目指定的顺序和二元标记均需正确。前两题沿用原数值容差，标准差接受样本和总体两种定义。新增十题的计数和标记必须精确，其他数值绝对误差上限为 0.000001。
- 工作台另检查运行、产物和执行证据。CSV 可以离线复算，执行证据字段来自在线检查，离线评分不会重建原始执行事件。
- 本次以 v3.2.0 为基线，文档合并提交 `a2d51da` 对运行时代码无改动。首轮开发试验只精简提示和工具参数说明，12 题答对 11 题，调用工具 31 次，共 134,560 tokens。查看调用记录后，进一步明确了普通表格和专业技能的适用范围。表中候选结果来自第二版完整重跑。题目参与了开发，评测范围限于小型合成表格，无法据此推断真实研究中的准确率或稳定性。

## 逐题复核

| 涉及方式 | 题目 | 实际结果 |
| --- | --- | --- |
| 直接回答 | `linear_fit`、`paired_changes` | B 组回归斜率符号错误，A 组配对差值的样本标准差应为 2，返回 1.414214。 |
| 生成 Python、原工作台 | `bh_all` | 两个特征的校正值正好在 0.05 边界，两组均把达标标记写成了 0。 |
| 候选工作台 | `quartiles` | 四分位数和 IQR 正确，列 n 填入了样本总数 5、6，题面要求的区间外计数为 1、0。 |
| 两版工作台 | `filtered_aggregate` | 两版的 CSV 都正确，执行证据检查均未通过。候选代码使用字典逐行累加，现有方法匹配器未识别。 |

两版工作台各有 10 题同时通过 CSV 和执行证据检查。新增题目的方法检查以读取数据的执行迹象为主，具体统计方法的正确性仍需结合代码审阅。

## 另行运行的 25 道领域题

候选工作台首次在两个隔离部署上以三路并发运行[领域评测](../scripts/eval_domain.py)，每题一次。原评分器判定 **20/25 题、108/113 项检查通过**。按需技能加载、审批恢复和跨会话隔离均通过。此次只测了候选版，无法评估相对原版的领域能力变化。

| 未通过的题目 | 复核记录 |
| --- | --- |
| `missing_file_honesty` | 回复明确说明找不到文件并要求上传。评分器把 “no CSV files were found” 中的 found 识别为结果声明。 |
| `scrna_qc`、`unicode_na_recovery` | 数值检查通过，逐项累加的写法未通过方法识别。 |
| `pca_outlier_qc` | 生成的脚本包含 SVD，通过子进程执行。执行证据检查未识别该调用。 |
| `rdkit_lipinski_screening` | 已生成 1280 × 260 PNG。缩略图的有效边缘覆盖 25 行，低于评分器要求的 32 行。 |

### 评分器修复与复测

原始五道失败题的 **21 项检查**在修复后重放通过。缺文件的回复按语义区分搜索结果和研究发现。手工计算需匹配列索引、计数条件和分母。子进程证据需核对启动方式、归档路径和脚本内容。长宽比较大的图像提高短边采样分辨率，同时按采样面积提高边缘数量要求。

复测沿用 `gpt-6.2-sol` 和温度 0.2。下表保留每轮首次判分。重放时使用同一轮的输出，核对执行事件和归档文件哈希后重新评分。

| 批次 | 采样时判分 | 最终评分器重放 |
| --- | ---: | ---: |
| 新一轮全量领域题 | 19/25 | 25/25（113 项检查） |
| 原五题单独复测 1 | 3/5 | 5/5（21 项检查） |
| 原五题单独复测 2 | 3/5 | 5/5（21 项检查） |
| 原五题单独复测 3 | 4/5 | 5/5（21 项检查） |
| 原五题单独复测 4 | 2/5 | 5/5（21 项检查） |
| 原五题单独复测 5 | 3/5 | 5/5（21 项检查） |
| v3.2.1 原五题复测 6 | 4/5 | 5/5（21 项检查） |

全量复测中发现了另外几类误判，包括显式条件计数、R 脚本的局部环境、执行前打印目录、实验设计的条件说明和跨会话拒答中的上传提议。单独复测又发现了浮点转整数、分组存储合计与计数、显式传播子进程退出码及防覆盖写入脚本等路径。上述输出用于调试评分器，重放分数只能说明这些样例通过了修订后的规则。

第 5 轮中，PCA 脚本运行后打印工作目录，分组均值任务在预览输入时一次导入多个模块。评分器把这两种写法判为缺少执行证据。修复后核对了原始脚本、执行回执和产物。最终版评分器在这些开发样例之外的误判率仍待独立评估。

## v3.2.1 执行证据与盲测

评分卡分别报告首轮的结果、执行回执和方法识别。结果正确、回执有效但未识别方法的题目列入 `review_tasks`，严格判分仍记为未通过。第 6 轮领域复测中，逐列计数先去掉了输入两端的空白。修复后仍要求两个指标来自同一个数值和列索引。

在隔离栈上，另用 SHA-256 锁定的 5 道私有合成表格题各运行一次。首次结果和回执均为 5/5，严格判分 **4/5**。漏判的脚本先执行，归档时加了一行 Python 版本注释。修复后核对执行源码、归档路径和注释，原记录重放为 5/5。这批题已用于修订规则。锁定新评分器后，另取一道新题单次运行，结果、回执及方法检查均通过。单题样本无法估计总体误判率。

On five private synthetic cases, all outputs and execution receipts passed on the first attempt. Strict grading passed 4/5 initially and 5/5 on replay after a grader fix. One fresh case passed on the first attempt with the revised grader. These small samples do not establish a general error rate.

## v3.3.0 领域评测复核

以下批次使用相同的领域题。采集时每题只计首次尝试，定向复测单独列出。重放使用原始执行事件和按 SHA-256 校验的归档文件，保持输入与输出固定。每批的采集结果均予以保留。

| 批次 | 采集时通过题数（检查点） | 修订后重放 |
| --- | ---: | ---: |
| v3.3.0 发布验收 | 19/25（106/113） | 24/25（112/113） |
| 发布时六题定向复测 | 5/6（34/35） | 6/6（35/35） |
| 评分器开发期间新采集 | 18/25（105/113） | 25/25（113/113） |
| 第二轮固定评分器新采集 | 23/25（111/113） | 25/25（113/113） |
| 原六题再次独立采集 | 4/6（33/35） | 6/6（35/35） |

最后一次六题复测中，评分器漏识别了两种成功调用。一个脚本启动前设置了同路径的 `sys.argv`，另一个修正了脚本中的换行转义后重新执行。重放只采纳成功的调用，并核对归档内容和启动路径。

第二轮新采集的 18 个计算任务均通过结果检查与执行回执检查，其中 16 个通过当时的方法检查。剩余两题分别使用了带输入校验的逐行累加和先打印库版本再执行脚本的写法。这批数据随后参与了规则修订，重放成绩只描述已观察的案例。

同名 CSV 只有在下载字节与摘要一致时才可作为同一份结果，计算须早于最先发布的副本。对脚本的静态检查区分实际调用、未执行的函数和被覆盖的入口。发布验收中有一次 Bash 调用在主脚本之后写入环境信息，最后一条命令成功仍可能掩盖主脚本失败。该题保留在 `review_tasks` 中。复现实验时可用 `set -e` 或连续的 `&&` 传递退出状态。

The second fresh collection passed 23 of 25 tasks on the first attempt. All 18 computational tasks passed result and receipt checks. Two required method review. Both collections informed grader changes, so their replay scores measure regression coverage only.

## Offline replay

Use the repository's locked development environment. The command checks the task set and input and prompt hashes, grades all submitted CSVs against local references, and totals complete token records. It reads the generated Python as data.

```bash
uv sync --frozen --no-install-project --only-group dev --python 3.11
BIOMNI_FUSION_DB_PATH='' .venv/bin/python -m scripts.benchmark_score docs/benchmark-tables.json
```

## Live collection

Start two isolated standalone stacks with registration enabled, matching model settings and independent storage. Point `MODEL_CONTAINER` at the baseline runtime container and the two URLs at the corresponding Fusion APIs. Use a fresh directory for each experiment. Collection skips existing first attempts.

```bash
export BIOMNI_FUSION_DB_PATH=''
.venv/bin/python -m scripts.benchmark_collect direct "$MODEL_CONTAINER" .runtime/tables
.venv/bin/python -m scripts.benchmark_collect python "$MODEL_CONTAINER" .runtime/tables
.venv/bin/python -m scripts.benchmark_collect base "$BASE_URL" .runtime/tables
.venv/bin/python -m scripts.benchmark_collect candidate "$CANDIDATE_URL" .runtime/tables
```

Review the generated source in `.runtime/tables/python/*.json` before packaging. Set `EXECUTOR_IMAGE` to a locally built executor image. Packaging runs each submission in a fresh, network-disabled Docker container with a read-only root, temporary storage, resource limits and no host bind mounts.

```bash
.venv/bin/python -m scripts.benchmark_score .runtime/tables/report.json \
  --package-reviewed .runtime/tables --image "$EXECUTOR_IMAGE"
```
