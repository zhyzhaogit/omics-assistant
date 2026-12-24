<div align="center">

# 组学助手 · Omics Assistant

**中文** | [English](README.en.md)

[![CI](https://github.com/zhyzhaogit/omics-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/zhyzhaogit/omics-assistant/actions/workflows/ci.yml)
[![Release](https://img.shields.io/badge/Release-v2.1.0-0E5A4D.svg)](https://github.com/zhyzhaogit/omics-assistant/releases/tag/v2.1.0)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.11](https://img.shields.io/badge/Python-3.11-3776AB)](pyproject.toml)
[![React 19](https://img.shields.io/badge/Web-React%2019%20%2B%20Vite-61DAFB)](services/fusion_web/package.json)

面向生信与临床科研的本地可复现数据分析工作台。
上传原始数据后，由隔离的 Python / Bash / R 容器执行计算，交付代码、图表、统计质控记录与 SHA-256 校验卷宗。

</div>

<p align="center">
  <img src="docs/assets/workbench-preview.png" alt="Omics Assistant v2.1.0 工作台界面" width="960" />
</p>

---

## 核心能力

- **数据先检与多组学统计门禁**：先读取真实输入文件再决定是否澄清；内置 Bulk RNA-seq、scRNA-seq、临床生存分析（Cox / KM）、蛋白与代谢组学的确定性质控校验，对混杂设计直接降级并如实说明，不编造统计量。
- **隔离执行与项目级 Python / R 环境**：Python / Bash 与 R / Bioconductor 运行在独立配额容器（`2 CPU / 3 GiB / 128 PID`）中；每个项目拥有独立的持久化 `uv`（Python）与 Posit P3M / Bioconductor（R）包叠加层，支持实时流式装包与缺失包人工审批（HITL）。
- **多标签工作台与专业探索组件**：对话、代码 Trace、产物文件与科学报告可并排查看；支持 20,000+ 行服务端分页虚拟表格、RDKit 2D 分子结构与成药性评估、qPCR 验证引物查询、执行器 CPU/内存实时遥测，以及 4 套无偏色主题（Paper / Clinical Slate × 明/暗）。
- **92 个内置生信技能与原生结构化工具调用**：运行时采用零 XML 胶水的 LangGraph 原生 Tool-Calling 引擎（`native_agent/`）与 L1/L2/L3 渐进式按需技能加载，支持直绑外部只读 MCP 工具与 stdlib SQLite 断点续跑；仓库内置 92 份生信分析技能文档（[`biomni/know_how/`](biomni/know_how/)），提供多阶段可执行研究方案库（`/app/protocols`）与结构化课题立项向导。
- **可追溯归档与专家签核**：保留最终可复现脚本、运行轨迹与文件 SHA-256 指纹；支持 PI 科研签核（签核后禁止删除关联产物）、导出含 `environment_lock.json` 与 `CHECKSUMS.sha256` 的离线卷宗 ZIP，以及可撤销的只读回放链接。

---

## 使用 AI 编程助手一键部署

如果你正在使用 **Claude Code、Codex、Cursor、OpenCode 或 Antigravity**，直接复制下方提示词发给 AI，即可自动完成环境检查、配置生成、构建启动与健康验证：

```text
请帮我在当前机器部署 Omics Assistant（组学助手，仓库地址：https://github.com/zhyzhaogit/omics-assistant.git）。请严格按以下步骤执行：

1. 前置检查：
   - 检查 git、docker、docker compose 是否可用，Docker daemon 是否运行中；
   - 检查默认端口 18002 是否被占用，可用磁盘是否 >= 10 GB；
   - 如尚未克隆仓库，克隆到当前目录（或先确认目标目录）并切到最新 v2.1.0 或 main。

2. 交互式收集必要配置（不要猜测，且绝不把密钥明文打印到日志或提交到 Git）：
   向我确认以下 4 项后，从 .env.example 复制生成 .env 并写入对应字段：
   - 本地管理员用户名与密码（BIOMNI_LOCAL_USERNAME / BIOMNI_LOCAL_PASSWORD，无默认密码）；
   - 大模型服务商与凭据（OpenAI / Anthropic / AWS Bedrock / OpenAI 兼容自定义接口的 Base URL、API Key、模型名）；
   - 是否允许局域网其他设备访问（否 -> BIOMNI_BIND_HOST=127.0.0.1；是 -> BIOMNI_BIND_HOST=0.0.0.0，并帮我查出本机局域网 IP）；
   - 是否启用完整 Bioconductor R 镜像（含 DESeq2/edgeR/limma，首次构建约需 10–20 分钟；若启用则设置 BIOMNI_EXECUTOR_R_DOCKERFILE=docker/standalone/Dockerfile.executor-r-omics）。
   保持 BIOMNI_LOAD_DATALAKE=false 以便快速启动。

3. 构建并启动服务：
   - 运行 docker compose up --build -d（切勿使用 down -v）；
   - 等待全部 4 个容器（executor-r-base、executor、biomni-runtime、fusion-api）均进入 healthy 状态；
   - 若任一容器异常，直接读取 docker compose logs 定位并协助修复。

4. 验收交付：
   - 验证 curl --fail http://127.0.0.1:<端口>/health 返回 {"status":"ok","service":"omics-assistant-api"}；
   - 验证 /api/v1/auth/config 返回 200，未登录访问 /api/v1/capabilities 返回 401；
   - 向我输出最终的本机访问地址、局域网访问地址（如开启）、登录用户名，以及日常启停命令。
```

---

## 手动快速启动

前置要求：**Docker 24+**（含 Compose v2）、**≥ 8 GB 内存**、**≥ 10 GB 可用磁盘**。使用根目录 [`docker-compose.yml`](docker-compose.yml) 可直接从零构建，无需下载 14 GB 外部数据湖。

### 1. 配置 `.env`

```bash
git clone https://github.com/zhyzhaogit/omics-assistant.git
cd omics-assistant
cp -n .env.example .env
```

编辑 `.env`，至少修改以下两处：
- **本地账号密码**：修改 `BIOMNI_LOCAL_PASSWORD`（无后备默认密码）。
- **大模型配置**：任选其一填写（`OPENAI_API_KEY`、`ANTHROPIC_API_KEY`，或 OpenAI 兼容接口 `BIOMNI_SOURCE=Custom` + `BIOMNI_CUSTOM_BASE_URL` + `BIOMNI_CUSTOM_API_KEY` + `BIOMNI_LLM_MODEL`）。

<details>
<summary>常用环境变量一览</summary>

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `BIOMNI_BIND_HOST` | `127.0.0.1` | 宿主机监听网卡；设为 `0.0.0.0` 可供同局域网设备通过 `http://<本机IP>:18002` 访问 |
| `BIOMNI_DEV_PORT` | `18002` | 宿主机访问端口 |
| `BIOMNI_ALLOW_REGISTER` | `true` | 是否允许在登录页自助注册新账号；仅单人使用时建议设为 `false` |
| `BIOMNI_LOAD_DATALAKE` | `false` | 保持 `false` 秒级冷启动；设为 `true` 将在启动时下载约 14 GB 上游数据湖 |
| `BIOMNI_MAX_GENERATE_CALLS` | `50` | 单轮对话最大模型生成轮次 |
| `BIOMNI_LLM_TIMEOUT_SECONDS` | `180` | 单次模型请求超时秒数（配合 `BIOMNI_LLM_MAX_RETRIES=3` 瞬态重试） |
| `BIOMNI_EXECUTOR_R_DOCKERFILE` | `docker/standalone/Dockerfile.executor-r-base` | 改为 `docker/standalone/Dockerfile.executor-r-omics` 可启用预装 `DESeq2` / `edgeR` / `limma` / `ggplot2` 的 Bioconductor 镜像 |
| `BIOMNI_MODEL_PROFILES_JSON` | 空 | 服务端白名单多模型档位 JSON（支持 `api_key_env` / `base_url_env`），供前端输入框按次切换模型 |
| `BIOMNI_MCP_SERVERS` | 空 | 外部/内置 stdio MCP 服务白名单配置（如 [`services/chem_mcp.py`](services/chem_mcp.py) 的 ChEMBL/PubChem + RDKit 工具） |

</details>

### 2. 构建并启动

```bash
docker compose up --build -d
docker compose ps
curl --fail http://127.0.0.1:18002/health
```

### 3. 访问与试跑示例数据

- 浏览器打开 `http://127.0.0.1:18002`（若设置了 `BIOMNI_BIND_HOST=0.0.0.0`，局域网内打开 `http://<本机IP>:18002`）。
- 首页内置 **`rna_seq_mini`** 示例（[`examples/rna_seq_mini/`](examples/rna_seq_mini/)，20 基因 × 6 样本），点击即可完整走通数据检查、差异分析、出图与报告校验。
- 停止服务：`docker compose down`（**不要加 `-v`**，否则会清空数据库与持久卷）。

---

## 系统架构

四层服务采用双网段隔离（`app-net` + `executor-net`）。`fusion-api` 与 `biomni-runtime` 以非 root（`1000:1000`）运行，执行容器仅挂在 `executor-net` 上，无法横向直连控制面或数据库；`/app/data` 以只读挂载。

```mermaid
flowchart TB
    Web["fusion_web<br/>React 19 / Vite SPA"]
    Api["fusion-api (:8002 -> 18002)<br/>app-net · non-root<br/>认证 / SQLite v6 + FTS5 / SSE / 治理与卷宗"]
    Runtime["biomni-runtime (:8001)<br/>app-net + executor-net · non-root<br/>原生 Tool-Calling / L1-L3 Skills / executor-proxy"]
    PyExec["executor (:8010)<br/>executor-net only<br/>Python / Bash · 2C 3G · uv overlay · Stop Proof"]
    RExec["executor-r-base (:8011)<br/>executor-net only<br/>R / Bioconductor · P3M overlay"]

    Web -- "REST + SSE" --> Api
    Api -- "HTTP Stream / Proxy" --> Runtime
    Runtime -- "Isolated Exec" --> PyExec
    PyExec -- "Profile Route" --> RExec
```

### 代码目录与上游边界

| 路径 | 职责与归属 |
| --- | --- |
| [`services/fusion_web/`](services/fusion_web/) | 自研前端工作台（React 19 / TypeScript / OpenAPI 强类型契约 / 路由级懒加载 / Zustand / Vitest） |
| [`services/fusion_api/`](services/fusion_api/) | 自研 FastAPI 控制面（认证、SQLite `v6` + FTS5 全文检索、SSE、产物哈希、多组学治理、Protocols、卷宗导出） |
| [`services/biomni_runtime/`](services/biomni_runtime/) | 自研运行时服务（`native_agent/` 原生结构化 Tool-Calling、L1/L2/L3 按需技能加载、SQLite 断点续跑、单向 `executor-proxy`） |
| [`services/executor/`](services/executor/) | 自研代码执行沙箱（进程组强杀、持久停止证明、项目级 Python/R 包叠加层、`/metrics` 遥测） |
| [`services/mcp_registry.py`](services/mcp_registry.py) / [`services/chem_mcp.py`](services/chem_mcp.py) | 自研 stdio MCP 注册表与 RDKit / ChEMBL / PubChem 化学信息学服务 |
| [`biomni/`](biomni/) | 基于斯坦福 [Biomni](https://github.com/snap-stanford/Biomni)（Apache-2.0），保留原始署名与许可证（见 [`NOTICE`](NOTICE)）；扩展了治理契约、统计门禁、记忆审稿、模型档位与 92 份内置技能文档 |
| [`docker/standalone/`](docker/standalone/) & [`deploy/`](deploy/) | 独立从零构建 Dockerfile、本地开发栈（[`deploy/compose.dev.yml`](deploy/compose.dev.yml)）与 HTTPS 反代配置（[`deploy/compose.prod-tls.yml`](deploy/compose.prod-tls.yml)） |

---

## 验证基线与使用边界

| 检查项 | 命令 | 当前结果 |
| --- | --- | --- |
| Python 离线测试 + Chromium E2E | `BIOMNI_FUSION_DB_PATH='' .venv/bin/python -m pytest -q` | **1,368 passed** + **10/10 Playwright E2E** |
| 代码规范与格式 | `ruff check . && ruff format --check .` | **0 错误**（359 文件全部对齐） |
| 前端类型、单测与构建 | `npm --prefix services/fusion_web run typecheck && npm --prefix services/fusion_web test && npm --prefix services/fusion_web run build` | **37 文件 / 307 用例通过**，入口包 `295.7 KiB`（`< 450 KiB` 门禁） |
| 真实 LLM 全栈烟测 | `python3 scripts/smoke_dev_stack.py` | **12/12 通过** |
| 25 项领域评测集 | `python3 scripts/eval_domain.py --selftest` | 离线 23 组正反例全绿；**25/25 真实任务全通**（输入 Token 较 `v2.0.0` 下降 **46.6%**，平均耗时下降 **43.0%**） |

**已知边界**：
- 数据库使用 SQLite（原生 `user_version` 管理，当前 `v6`），定位为**单机或可信局域网内的课题组工作台**，请勿直接裸露到公网；公网/内网 HTTPS 接入请使用 [`deploy/compose.prod-tls.yml`](deploy/compose.prod-tls.yml)。
- 外部上游数据湖中部分数据集仅限非商业学术使用，如开启 `BIOMNI_LOAD_DATALAKE=true` 需先核对 [`license_info.md`](license_info.md)。

---

## 许可与致谢

- 第一方代码采用 [Apache-2.0](LICENSE) 许可发布。
- 智能体内核部分源自斯坦福 [Biomni](https://github.com/snap-stanford/Biomni) 项目，原始署名与声明见 [`NOTICE`](NOTICE)。
