<div align="center">

# 组学助手 · Omics Assistant `v2.0.0`

**中文说明** | [English](README.en.md)

[![CI](https://github.com/zhyzhaogit/omics-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/zhyzhaogit/omics-assistant/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.11](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)](docker/standalone/requirements-runtime.txt)
[![React 19](https://img.shields.io/badge/Frontend-React%2019%20%2B%20Vite-61DAFB?logo=react&logoColor=black)](services/fusion_web/package.json)
[![Docker Compose](https://img.shields.io/badge/Deploy-Docker%20Compose-2496ED?logo=docker&logoColor=white)](docker-compose.yml)

**面向可复现科学计算的智能组学分析工作台**
上传真实数据文件并用自然语言描述分析需求，智能体先检查数据、仅在影响统计或生物学正确性时澄清，在隔离的 Python / R 容器中执行计算，并交付报告、图表、可复现脚本与产物 SHA-256 指纹。

</div>

<p align="center">
  <img src="docs/assets/workbench-preview.png" alt="Omics Assistant v2.0.0 工作台界面：青瓷矿物纸主题、TCGA-LUAD 统计分析报告、多标签停靠查看器、SHA-256 指纹与执行器实时算力遥测" width="960" />
</p>

> **产品定位（v2.0.0 GA）**：面向科研 PI、生信工程师与临床研究者的原创可复现多组学工作台——支持 **课题研究台立项向导（Study Hub）**、**Bulk RNA-seq / 单细胞 scRNA-seq / 临床队列 Cox·KM 生存回归 / 蛋白与代谢组学确定性统计门禁**、**科研记忆驱动的对抗审查（CriticAgent × ScientificMemories）**、**PI 专家 SHA-256 加密签核封板与防删卷宗（Dossier ZIP）**、**20,000+ 行虚拟化结果表探索**、**RDKit 二维化学结构与成药性工作台**以及 **可执行多阶段研究方案中心（Protocols Hub）**。

---

## 系统架构

四层解耦服务链，通过标准 HTTP / SSE 与受控隔离边界通信：

```mermaid
flowchart TB
    Web["React 19 / Vite SPA<br/>(services/fusion_web/)"]
    Api["Fusion API Control Plane<br/>(services/fusion_api/, :8002 -> host 18002)<br/>Auth / SQLite / SSE / 产物哈希对账 / 卷宗 ZIP"]
    Runtime["Biomni A1 Runtime<br/>(services/biomni_runtime/, :8001)<br/>任务理解 / 工具循环 / 协议映射 / MCP 注入"]
    PyExec["Python / Bash Executor<br/>(services/executor/, :8010)<br/>进程组强杀 / 2C·3G·128PID / 持久停止证明"]
    RExec["R / Bioconductor Executor<br/>(services/executor/, :8011)<br/>可选 DESeq2 / edgeR / limma 镜像"]

    Web -- "REST + SSE" --> Api
    Api -- "HTTP Stream" --> Runtime
    Runtime -- "Isolated Exec API" --> PyExec
    PyExec -- "Profile Route" --> RExec
```

### 上游 Biomni 与自研工程层边界

| 层级 | 路径 | 归属与主要改动 |
| --- | --- | --- |
| **上游智能体内核** | `biomni/` | 基于斯坦福 [Biomni](https://github.com/snap-stanford/Biomni)（Apache-2.0），保留原始署名、命名空间与许可证（详见 [`NOTICE`](NOTICE)）；在此基础上补充了运行溯源、统计诚实守卫与治理契约 |
| **前后端解耦控制面** | `services/fusion_api/`、`services/fusion_web/` | **自研**：FastAPI 控制面（认证、SQLite schema 管理、SSE 流、产物 SHA-256 对账、卷宗 ZIP 导出）与 React 19 / Vite 三栏工作台 |
| **隔离沙箱与生命周期** | `services/executor/`、`docker/standalone/` | **自研**：Python / Bash 与可选 Bioconductor R 容器分离，配额限制（2C / 3G / 128 PID）、进程组超时强杀与持久停止证明（Durable Stop Proof） |
| **运行时桥接与 MCP 工具** | `services/biomni_runtime/`、`services/mcp_registry.py`、`services/chem_mcp.py` | **自研**：受控运行时桥接、动态 stdio MCP 白名单注册、RDKit 成药性筛选与 ChEMBL / PubChem 查询服务 |
| **测试、烟测与领域评测** | `tests/`、`scripts/eval_domain.py`、`scripts/smoke_dev_stack.py` | **自研**：1,603 项 Python 离线用例（含 7 项 Chrome E2E）、303 项前端 Vitest 用例、独立栈 12/12 烟测及 22 项端到端领域 Eval（含报错自愈与防幻觉） |

---

## 三步快速启动（从零构建，开箱即用）

仓库根目录提供了可直接从零构建的 [`docker-compose.yml`](docker-compose.yml)（无需预构建私有镜像或下载 ~14 GB 外部数据湖）。

### 1. 准备环境变量

```bash
cp -n .env.example .env
```

编辑 `.env`，至少配置以下两项：
- **本地登录密码**：修改 `BIOMNI_LOCAL_PASSWORD`（无默认后备密码）。
- **大模型凭据**：配置任意可用 Provider，例如 `OPENAI_API_KEY`、`ANTHROPIC_API_KEY`，或 OpenAI 兼容的 `BIOMNI_SOURCE=Custom` + `BIOMNI_CUSTOM_BASE_URL` + `BIOMNI_CUSTOM_API_KEY` + `BIOMNI_LLM_MODEL`。

<details>
<summary>常用可选配置（轻量启动 / 推理预算 / Bioconductor R / 外部 MCP 服务）</summary>

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `BIOMNI_LOAD_DATALAKE` | `false` | 保持 `false` 可秒级冷启动并直接分析上传文件；设为 `true` 将在启动时加载上游 ~14 GB 数据湖 |
| `BIOMNI_MAX_GENERATE_CALLS` | `50` | 单轮对话最大模型生成轮次限制（`docker-compose.yml` 默认 `50`，配合上下文压缩与死循环守卫自动收敛） |
| `BIOMNI_LLM_TIMEOUT_SECONDS` | `180` | 单次 LLM 请求 HTTP 超时秒数；配合有界瞬态流重试（`BIOMNI_LLM_MAX_RETRIES`，默认 `3`）兜底上游 5xx 与断流 |
| `BIOMNI_EXECUTOR_R_DOCKERFILE` | `docker/standalone/Dockerfile.executor-r-base` | 设为 `docker/standalone/Dockerfile.executor-r-omics` 可启用含 `DESeq2`、`edgeR`、`limma`、`ggplot2`、`pheatmap` 的 Bioconductor R 执行器 |
| `BIOMNI_MCP_SERVERS` | 空 | 管理员配置的外部 stdio MCP 服务 JSON 列表（如内置 ChEMBL/PubChem + RDKit 药化服务 [`services/chem_mcp.py`](services/chem_mcp.py)），通过 [`services/mcp_registry.py`](services/mcp_registry.py) 白名单校验并自动注入运行时 |
| `BIOMNI_MODEL_PROFILES_JSON` | 空 | 服务端白名单多模型档位 JSON 配置（例如 `Fast` / `Standard` / `Deep`），支持 `api_key_env` / `base_url_env` 间接引用，供前端输入框按次安全切换模型 |
| `BIOMNI_BIND_HOST` | `127.0.0.1` | 宿主机监听地址；设为 `0.0.0.0` 可开放给可信局域网内其他设备访问（如 `http://<LAN-IP>:18002`） |

</details>

### 2. 构建并启动服务

```bash
docker compose up --build -d
docker compose ps
curl --fail http://127.0.0.1:18002/health
```

### 3. 打开工作台并试跑示例数据

- **Web 界面**：访问 `http://127.0.0.1:18002/app/`（注册或使用 `.env` 本地账号登录）。
- **示例数据体验**：上传 [`examples/rna_seq_mini/counts.csv`](examples/rna_seq_mini/counts.csv) 与 [`examples/rna_seq_mini/metadata.csv`](examples/rna_seq_mini/metadata.csv)（20 基因 × 6 样本，见 [`examples/rna_seq_mini/README.md`](examples/rna_seq_mini/README.md)），即可一键复现上图差异表达与火山图分析。
- **全栈烟测**：`python3 scripts/smoke_dev_stack.py`
- **停止服务**：`docker compose down`（持久化数据保存在 Docker 命名卷；加 `-v` 可清空卷数据）。

> 默认绑定 `127.0.0.1:18002`（可通过 `BIOMNI_BIND_HOST` 与 `BIOMNI_DEV_PORT` 调整）。当前定位为单用户/可信局域网研究工作台，**请勿直接暴露至公网**。

---

## 核心特性与工程边界

- **数据先检与统计诚实**：先读取真实输入文件再决定是否澄清；混杂设计时诚实降级为描述性统计，不跳过代码执行编造结果，不伪造调整后 p 值或 FDR。
- **隔离执行、可变项目环境与可靠取消**：Executor 强制容器配额（**2 CPU / 3 GiB / 128 PID**、单线程 BLAS 限制、并发上限 2、磁盘预检）并支持 **Python 实时有界流式输出**、`SystemExit` 不杀会话命名空间、大脚本规避 `ARG_MAX`、持久 stdio MCP 会话复用与 `chem_mcp` 429/5xx 重试；每个项目拥有独立持久化的 **Python（`uv` overlay）+ R（Posit P3M `trixie` CRAN / Bioconductor 预编译二进制）** 覆盖环境（默认 2 GiB 配额，共享 `omics-envs` 卷），支持工作台 **SSE 实时流式装包日志**、一键重置回收与智能体缺失包 **HITL 安装审批**（`RequestPackageInstall`）；控制面采用增量 SSE 订阅、SQL 聚合与无笛卡尔积会话查询，运行时内置 `ToolRetriever` 缓存/记账与 LRU/TTL 淘汰；取消或超时强杀整棵进程组并落盘持久停止证明，配合重启围栏墓碑与前端退避重连/`rAF` 流式合并保障长任务流畅与可靠。
- **全链路可追溯交付**：自动保存最终可重运行脚本、记录技能与环境指纹及产物 SHA-256 哈希，导出卷宗 ZIP 自动包含锁定项目 Python/R 覆盖包的 `environment_lock.json` 与只读复现链接。
- **已知边界**：持久化使用 SQLite 原生 `user_version`（当前 `v5`）管理 schema；容器网络采用 `app-net` 与 `executor-net` 双网段隔离（`fusion-api` 与 `biomni-runtime` 以非 root `1000:1000` 运行，阻断执行容器向控制面的横向访问）；尚未定位为多租户公网 SaaS，本地复用预构建镜像与只读数据湖的开发编排请使用 [`deploy/compose.dev.yml`](deploy/compose.dev.yml)（详见 [`deploy/README.md`](deploy/README.md)）。

---

## 评测与质量门禁

详细实测记录见 [22 项领域评测与 RDKit/MCP 验证报告（2026-12-05）](docs/benchmark-eval-2026-12-05.md) 与 [端到端烟测报告（2026-12-02）](docs/benchmark-eval-2026-12-02.md)：

| 验证维度 | 命令 / 脚本 | 实测结果 |
| --- | --- | --- |
| 独立构建栈端到端烟测（真实 LLM） | `python3 scripts/smoke_dev_stack.py` | **12/12 通过**（0 跳过） |
| 22 项自动化 Eval 评测（核心组学 / 防幻觉 / 自愈 / RDKit） | `python3 scripts/eval_domain.py` | 全量运行 **21/22（95.5%）**（`corrupted_csv` 拒绝伪造状态 CSV 修正评分器复跑 **1/1** 通过），核心 **9/9**、自愈 **3/3**、RDKit 药化 **3/3**、Token/自愈全遥测 |
| Python 离线单元测试 | `BIOMNI_FUSION_DB_PATH='' .venv/bin/python -m pytest -q` | 覆盖 API / Runtime / Executor / 可变环境 / HITL / 多组学治理与签核 / 虚拟大表 / Protocols / 双网安全与 RDKit+MCP 回归（**1,603 passed** 本地离线门禁，含 7 项 headless Chrome E2E，全仓 430 文件 Ruff 零违规，GitHub Actions CI 全绿） |
| 重型生信包流式安装实测 | `POST /api/v1/projects/{id}/packages/stream` | Bioconductor **`limma 3.66.0`**：**16.84s**（46 个实时日志块）；Python **`lifelines 0.30.3`**（22 包）：**11.9s**（44 个实时日志块，`336 MB / 2 GiB`）；均通过真实统计计算与 `environment_lock.json` 校验 |
| 前端类型检查、单测与生产构建 | `npm --prefix services/fusion_web run typecheck && npm --prefix services/fusion_web test && npm --prefix services/fusion_web run build` | TypeScript 零错误，**36 个测试文件 / 303 项用例**全部通过，Vite 生产分包构建通过 |

---

## 目录结构

| 路径 | 说明 |
| --- | --- |
| [`services/fusion_web/`](services/fusion_web/) | React 19 / Vite / Zustand 前端工作台与 Vitest 测试 |
| [`services/fusion_api/`](services/fusion_api/) | FastAPI 控制面（认证、会话、SQLite、SSE、产物对账与报告导出） |
| [`services/biomni_runtime/`](services/biomni_runtime/) | Biomni A1 运行时包装、执行桥接与运行溯源 |
| [`services/executor/`](services/executor/) | Python / Bash / R 隔离执行服务与资源配额保护 |
| [`services/mcp_registry.py`](services/mcp_registry.py) | 通用 stdio MCP 服务器配置解析、白名单校验与运行时调用辅助 |
| [`services/chem_mcp.py`](services/chem_mcp.py) | RDKit 成药性筛选（Lipinski / QED / TPSA / Morgan Tanimoto / 2D 结构出图）与 ChEMBL/PubChem MCP 服务 |
| [`biomni/`](biomni/) | 上游 Biomni A1 智能体内核、适配层、治理契约与报告模块 |
| [`docker/standalone/`](docker/standalone/) | 面向外部用户的从零构建 Dockerfile（含可选 `Dockerfile.executor-r-omics`） |
| [`deploy/`](deploy/) | 本机复用预构建镜像与只读数据湖的开发编排（`compose.dev.yml`） |
| [`examples/rna_seq_mini/`](examples/rna_seq_mini/) | 开箱即用的 20 基因 × 6 样本 Bulk RNA-seq 最小演示数据集 |
| [`tests/`](tests/) | 离线单元测试与回归套件 |
| [`docs/`](docs/README.md) | 架构契约、评测报告、验收记录与历史调研归档 |

---

## 致谢与许可

- 本项目包含来自斯坦福 [Biomni](https://github.com/snap-stanford/Biomni) 项目的上游软件，保留其原始署名与 Apache-2.0 许可证，详见 [`LICENSE`](LICENSE) 和 [`NOTICE`](NOTICE)。
- 若启用或接入上游外部数据湖，请注意部分数据集仅限非商业学术用途，商用前需完成独立合规审查，详见 [`license_info.md`](license_info.md) 与[品牌边界说明](docs/product-rebrand-2026-10-19.md)。
