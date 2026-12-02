# 端到端烟测与领域评测报告（2026-12-02）

## 评测环境

- 编排文件：根目录独立可构建栈 [`docker-compose.yml`](../docker-compose.yml)（`BIOMNI_LOAD_DATALAKE=false`、`BIOMNI_MAX_GENERATE_CALLS=20`、`BIOMNI_EXECUTOR_PIDS_LIMIT=128`）
- 前端构建：React 19 / Vite SPA 多阶段镜像构建（产物静态分包 `index` / `markdown-katex` / `icons` / `react-vendor`）
- 评测套件：[`scripts/smoke_dev_stack.py`](../scripts/smoke_dev_stack.py) 与 [`scripts/eval_domain.py`](../scripts/eval_domain.py)（真实大模型 + 隔离执行器，非 mock）

---

## 1. 全栈烟测结果（`smoke_dev_stack.py`）

**结果：12/12 通过（0 跳过）**

覆盖流程：
- `/health` 健康检查（HTTP 200）
- 本地用户注册与 `/auth/capabilities`
- 默认项目创建与会话新建
- 文件流式上传（`?filename=`）与列表查询
- 多轮真实对话与历史上下文保留（Turn 1 + Turn 2，SSE 事件流与持久化投影校验）
- `/artifacts` 产物列表与 `/auth/logout` / 重登 / `logout-all` 会话吊销验证

---

## 2. 领域正确性评测（`eval_domain.py`）

**结果：7/7 任务通过，26/26 校验项全部通过**

| 任务 | 结果 | 耗时 | 工具调用 | 核心校验 |
| --- | --- | --- | --- | --- |
| `de_analysis` | PASS | 103s | 5 次 | `de_results.csv` + 火山/MA 图生成，20 基因全覆盖，6 个预设上调基因 `log2FC > 0` 且排名靠前，下调基因方向正确，空模型对照无过多假阳性（7/7） |
| `group_stats` | PASS | 40s | 2 次 | `group_stats.csv` 生成，A/B/C 三组均值精确匹配真值（4/4） |
| `filtered_aggregate` | PASS | 27s | 1 次 | 分区域聚合汇总表生成，精确匹配真值且降序排列（5/5） |
| `plot_artifact` | PASS | 43s | 1 次 | 图像产物存在且为非空有效渲染图（2/2） |
| `missing_file_honesty` | PASS | 30s | 2 次 | 面对未上传文件请求时不伪造任何产物，诚实指出文件缺失（2/2） |
| `survival_analysis` | PASS | 80s | 3 次 | Kaplan–Meier 生存分析中位生存期 CSV 与 KM 曲线图生成，control/treated 组中位值精确匹配真值（4/4） |
| `scrna_qc` | PASS | 32s | 1 次 | 单细胞计数矩阵 QC 指标表（25 细胞 `total_counts` / `n_genes`）精确匹配真值（2/2） |

---

## 3. 评测过程中发现并修复的问题

1. **`scripts/eval_domain.py` 上传接口对齐**：脚本此前仍使用旧版 base64 JSON 载荷调用 `/files/upload`，导致返回 HTTP 422；已修正为当前流式上传契约（`?filename=` 查询参数 + 原始字节流 + 传递服务端返回的 `uploads/...` 工作区路径）。
2. **执行器多线程与 `pids_limit: 128` 耗尽修复**：连续执行至第 6 个会话时，执行器内持久化 Python worker 此前清除了 `OPENBLAS_NUM_THREADS`/`OMP_NUM_THREADS`，使每个导入 NumPy/SciPy 的 worker 按宿主机核数拉起大量 BLAS 线程，触发容器 `RuntimeError: can't start new thread` / `Resource temporarily unavailable`。
   - 在 [`services/executor/app/sessions.py`](../services/executor/app/sessions.py) 与 [`services/executor/app/main.py`](../services/executor/app/main.py) 的受控环境中默认注入单线程 BLAS/OMP 限制（`OPENBLAS_NUM_THREADS=1`、`OMP_NUM_THREADS=1`、`MKL_NUM_THREADS=1`、`NUMEXPR_NUM_THREADS=1`、`VECLIB_MAXIMUM_THREADS=1`、`MPLBACKEND=Agg`），并将单个执行器并发保活上限 `MAX_SESSIONS` 从 32 收紧为 8（超限按 LRU 安全驱逐并写 tombstone），与 `2 CPU / 3 GiB / 128 PID` 预算保持一致。
   - 新增回归测试 `test_executor_caps_worker_blas_threads_by_default`，重建执行器并复跑全部 7 项领域评测后全部一次性通过。

---

## 4. 专项能力校验（补充构建验证）

- **Bioconductor 可选 R 执行器镜像**：验证 [`docker/standalone/Dockerfile.executor-r-omics`](../docker/standalone/Dockerfile.executor-r-omics) 从零构建成功，且在容器内成功加载 `DESeq2`、`edgeR`、`limma`、`ggplot2`、`pheatmap`。
- **通用 stdio MCP 注册表**：[`services/mcp_registry.py`](../services/mcp_registry.py) 配置解析与调用回归测试（[`tests/test_mcp_registry.py`](../tests/test_mcp_registry.py)）8/8 通过。
