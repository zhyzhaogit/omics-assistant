<div align="center">

# 组学助手 · Omics Assistant

**中文** | [English](README.en.md)

[![CI](https://github.com/zhyzhaogit/omics-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/zhyzhaogit/omics-assistant/actions/workflows/ci.yml)
[![Release](https://img.shields.io/badge/Release-v2.1.1-0E5A4D.svg)](https://github.com/zhyzhaogit/omics-assistant/releases/tag/v2.1.1)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.11](https://img.shields.io/badge/Python-3.11-3776AB)](pyproject.toml)
[![React 19](https://img.shields.io/badge/Web-React%2019%20%2B%20Vite-61DAFB)](services/fusion_web/package.json)

面向生信与临床科研的本地可复现数据分析工作台。
上传原始数据后，由隔离的 Python / Bash / R 容器执行计算，交付代码、图表、统计质控记录与 SHA-256 校验卷宗。

</div>

<p align="center">
  <img src="docs/assets/workbench-preview.png" alt="Omics Assistant v2.1.1 工作台界面" width="960" />
</p>

---

## 核心能力

- **数据先检与多组学统计门禁**：先读取真实输入文件再决定是否澄清；内置 Bulk RNA-seq、scRNA-seq、临床生存分析（Cox / KM）、蛋白与代谢组学的确定性质控校验，对混杂设计直接降级并如实说明，不编造统计量。
- **隔离执行与项目级 Python / R 环境**：Python / Bash 与 R / Bioconductor 运行在独立配额容器（`2 CPU / 3 GiB / 128 PID`）中；每个项目拥有独立的持久化 `uv`（Python）与 Posit P3M / Bioconductor（R）包叠加层，支持实时流式装包与缺失包人工审批（HITL）。
- **多标签工作台与专业探索组件**：对话、代码 Trace、产物文件与科学报告可并排查看；支持 20,000+ 行服务端分页虚拟表格、RDKit 2D 分子结构与成药性评估、qPCR 验证引物查询、执行器 CPU/内存实时遥测，以及 4 套无偏色主题（Paper / Clinical Slate × 明/暗）。
- **92 个内置生信技能与原生结构化工具调用**：运行时采用零 XML 胶水的 LangGraph 原生 Tool-Calling 引擎（`native_agent/`）与 L1/L2/L3 渐进式按需技能加载，支持直绑外部只读 MCP 工具。Fusion API 通过 SQLite 保存待审批任务的恢复信息；仓库内置 92 份生信分析技能文档（[`biomni/know_how/`](biomni/know_how/)），提供多阶段可执行研究方案库（`/app/protocols`）与结构化课题立项向导。
- **可追溯归档与专家签核**：保留最终可复现脚本、运行轨迹与文件 SHA-256 指纹；支持 PI 科研签核（签核后禁止删除关联产物）、导出含 `environment_lock.json` 与 `CHECKSUMS.sha256` 的离线卷宗 ZIP，以及可撤销的只读回放链接。

---

## 使用 AI 编程助手一键部署

如果你正在使用 **Claude Code、Codex、Cursor、OpenCode 或 Antigravity**，直接复制下方提示词发给 AI，即可自动完成环境检查、配置生成、构建启动与健康验证：

```text
请帮我在当前机器部署 Omics Assistant（组学助手，仓库地址：https://github.com/zhyzhaogit/omics-assistant.git）。请严格按以下步骤执行：

1. 前置检查：
   - 检查 git、docker、docker compose 是否可用，Docker daemon 是否运行中；
   - 检查默认端口 18002 是否被占用，可用磁盘是否 >= 10 GB；
   - 如尚未克隆仓库，克隆到当前目录（或先确认目标目录）并切到最新 v2.1.1 或 main。

2. 交互式收集必要配置（不要猜测，且绝不把密钥明文打印到日志或提交到 Git）：
   确认以下 4 项。仅当 .env 不存在时从 .env.example 复制，请让我在本机填写密码和密钥。
   - 本地管理员用户名与密码（BIOMNI_LOCAL_USERNAME / BIOMNI_LOCAL_PASSWORD，无默认密码）；
   - 大模型服务商与凭据（OpenAI / Anthropic / AWS Bedrock / OpenAI 兼容自定义接口的 Base URL、API Key、模型名）；
   - 是否允许局域网其他设备访问（否 -> BIOMNI_BIND_HOST=127.0.0.1；是 -> BIOMNI_BIND_HOST=0.0.0.0，并帮我查出本机局域网 IP）；
   - 是否启用完整 Bioconductor R 镜像（含 DESeq2/edgeR/limma，首次构建约需 10–20 分钟；若启用则设置 BIOMNI_EXECUTOR_R_DOCKERFILE=docker/standalone/Dockerfile.executor-r-omics）。
   保持 BIOMNI_LOAD_DATALAKE=false 以便快速启动。

3. 构建并启动服务：
   - 运行 docker compose up --build -d（切勿使用 down -v）；
   - 等待全部 5 个容器（egress-proxy、executor-r-base、executor、biomni-runtime、fusion-api）均进入 healthy 状态；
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
- **大模型配置**：在 [`.env.example`](.env.example) 中选择一组配置，设置 `BIOMNI_SOURCE`、`BIOMNI_LLM_MODEL` 及对应凭据。使用兼容接口时设置 `BIOMNI_SOURCE=Custom`，并填写 `BIOMNI_CUSTOM_BASE_URL` 和 `BIOMNI_CUSTOM_API_KEY`。

<details>
<summary>常用环境变量一览</summary>

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `BIOMNI_BIND_HOST` | `127.0.0.1` | 宿主机监听网卡；设为 `0.0.0.0` 可供同局域网设备通过 `http://<本机IP>:18002` 访问 |
| `BIOMNI_DEV_PORT` | `18002` | 宿主机访问端口 |
| `BIOMNI_ALLOW_REGISTER` | `true` | 是否允许在登录页自助注册新账号；仅单人使用时建议设为 `false` |
| `BIOMNI_LOAD_DATALAKE` | `false` | 默认部署使用上传文件，数据湖卷以只读方式挂载 |
| `BIOMNI_MAX_GENERATE_CALLS` | `50` | 单轮对话最大模型生成轮次 |
| `BIOMNI_LLM_TIMEOUT_SECONDS` | `180` | 单次模型请求超时秒数 |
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

默认部署包含 5 个服务，使用 `app-net`、`executor-net` 和 `egress-net` 三个网络。执行器通过 `egress-proxy` 按白名单访问外网。`fusion-api` 与 `biomni-runtime` 以非 root（`1000:1000`）运行，执行容器仅挂在 `executor-net` 上，无法横向直连控制面或数据库；`/app/data` 以只读挂载。

```mermaid
flowchart TB
    Web["fusion_web<br/>React 19 / Vite SPA"]
    Api["fusion-api (:8002 -> 18002)<br/>app-net · non-root<br/>认证 / SQLite v6 + FTS5 / SSE / 治理与卷宗"]
    Runtime["biomni-runtime (:8001)<br/>app-net + executor-net · non-root<br/>原生 Tool-Calling / L1-L3 Skills / executor-proxy"]
    PyExec["executor (:8010)<br/>executor-net only<br/>Python / Bash · 2C 3G · uv overlay · Stop Proof"]
    RExec["executor-r-base (:8011)<br/>executor-net only<br/>R / Bioconductor · P3M overlay"]

    Proxy["egress-proxy (:3128)<br/>executor-net + egress-net"]

    Web -- "REST + SSE" --> Api
    Api -- "HTTP Stream / Proxy" --> Runtime
    Runtime -- "Isolated Exec" --> PyExec
    PyExec -- "Profile Route" --> RExec
    PyExec --> Proxy
    RExec --> Proxy
```

### 代码目录与上游边界

| 路径 | 职责与归属 |
| --- | --- |
| [`services/fusion_web/`](services/fusion_web/) | 自研前端工作台（React 19 / TypeScript / OpenAPI 强类型契约 / 路由级懒加载 / Zustand / Vitest） |
| [`services/fusion_api/`](services/fusion_api/) | 自研 FastAPI 控制面（认证、SQLite `v6` + FTS5 全文检索、SSE、产物哈希、多组学治理、Protocols、卷宗导出） |
| [`services/biomni_runtime/`](services/biomni_runtime/) | 自研运行时服务（`native_agent/` 原生结构化 Tool-Calling、L1/L2/L3 按需技能加载、默认内存中的图检查点、单向 `executor-proxy`） |
| [`services/executor/`](services/executor/) | 自研代码执行沙箱（进程组强杀、持久停止证明、项目级 Python/R 包叠加层、`/metrics` 遥测） |
| [`services/mcp_registry.py`](services/mcp_registry.py) / [`services/chem_mcp.py`](services/chem_mcp.py) | 自研 stdio MCP 注册表与 RDKit / ChEMBL / PubChem 化学信息学服务 |
| [`biomni/`](biomni/) | 基于斯坦福 [Biomni](https://github.com/snap-stanford/Biomni)（Apache-2.0），保留原始署名与许可证（见 [`NOTICE`](NOTICE)）；扩展了治理契约、统计门禁、记忆审稿、模型档位与 92 份内置技能文档 |
| [`docker/standalone/`](docker/standalone/) & [`deploy/`](deploy/) | 独立从零构建 Dockerfile、本地开发栈（[`deploy/compose.dev.yml`](deploy/compose.dev.yml)）与 HTTPS 反代配置（[`deploy/compose.prod-tls.yml`](deploy/compose.prod-tls.yml)） |

---

## v2.1.1 发布验证

候选提交 `a908fad` 使用 `gpt-6.2-sol` 完成一轮真实评测，每题一次，**25/25 项通过，77/77 个检查通过**。本轮在合成差异分析任务中明确了样本独立、未配对的设计。使用收紧后的判分器复核同一批回答和 45 份归档产物，79/79 个检查通过。复核包含每份产物的 SHA-256 校验。复现命令见[贡献指南](CONTRIBUTING.md)。

### v2.1.0 历史基线

[v2.1.0 发布检查](https://github.com/zhyzhaogit/omics-assistant/actions/runs/51542348011) 对应提交 `3b95aea`。

| 发布检查 | 结果 |
| --- | --- |
| Python 作业 | 1,357 项通过，跳过 10 项浏览器测试和 1 项前端类型检查与构建。对应检查由 E2E 和 Web 作业执行 |
| Web 作业 | API 类型同步、类型检查、构建及 307 项测试通过，入口包 295.7 KiB，限额 450 KiB |
| Chromium E2E 作业 | 10 项通过，0 项跳过 |
| Compose 作业 | 独立部署和开发栈配置校验通过 |
| 离线领域自测 | `python3 scripts/eval_domain.py --selftest` 验证 23 组判分样例 |

**真实模型评测**　保存的全量记录为 v2.0.0 基线 20/25、v2.1 开发版 22/25。同组任务的输入量从 1,909,641 降至 1,020,433 tokens，平均耗时从 55.40 秒降至 31.55 秒。v2.1.0 发布前对余下 3 项分别复测，均通过。

**已知边界**：
- 数据库使用 SQLite（原生 `user_version` 管理，当前 `v6`），定位为**单机或可信局域网内的课题组工作台**，请勿直接裸露到公网；公网/内网 HTTPS 接入请使用 [`deploy/compose.prod-tls.yml`](deploy/compose.prod-tls.yml)。
- 外部上游数据湖中部分数据集仅限非商业学术使用，如开启 `BIOMNI_LOAD_DATALAKE=true` 需先核对 [`license_info.md`](license_info.md)。

---

## 许可与致谢

- 第一方代码采用 [Apache-2.0](LICENSE) 许可发布。
- 智能体内核部分源自斯坦福 [Biomni](https://github.com/snap-stanford/Biomni) 项目，原始署名与声明见 [`NOTICE`](NOTICE)。
