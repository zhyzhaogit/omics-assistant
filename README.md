# 组学助手 · Omics Assistant

**中文说明** | [English](README.en.md)

**组学助手（Omics Assistant）** 是一个面向可复现科学计算的智能组学分析工作台。用户直接上传数据文件并用自然语言描述分析需求后，系统会先检查真实数据、仅在影响统计或生物学正确性时发起必要澄清，随后在隔离的 Python / R 执行器中运行分析脚本，并交付报告、图表、可独立复现的代码及完整执行指纹。

> 产品定位：支持多组学与通用数据分析（目前 **bulk RNA-seq** 流程验证最为完整，其他组学与表格数据采用通用执行与结果归档边界）。

---

## 系统架构

四层解耦服务链，全部通过标准 HTTP / SSE 通信：

```text
React 19 / Vite SPA (services/fusion_web/)
    │  REST + SSE 实时事件流
    ▼
Fusion API Control Plane (services/fusion_api/, :8002 → 宿主 18002)
    │  会话管理 / 认证 / SQLite 持久化 / 产物哈希对账 / 卷宗归档
    ▼
Biomni A1 Runtime (services/biomni_runtime/, :8001)
    │  任务理解 / 工具调用 / 协议映射 (biomni/agent/runtime_adapter.py)
    ▼
Executor & R-base Executor (services/executor/, :8010 & :8011)
       进程组隔离执行 / 资源配额限制 / 持久化停止证明
```

---

## 快速启动（从零构建，开箱即用）

仓库根目录提供了可直接从零构建的 [`docker-compose.yml`](docker-compose.yml)（无需预构建私有镜像或 14 GB 外部数据湖）。

### 1. 准备环境变量

```bash
cp -n .env.example .env
```

编辑 `.env`，至少配置以下两项：
- **本地登录密码**：修改 `BIOMNI_LOCAL_PASSWORD`（无默认后备密码）。
- **大模型凭据**：配置任意一个可用 provider，例如 `OPENAI_API_KEY`、`ANTHROPIC_API_KEY`，或 OpenAI 兼容的 `BIOMNI_SOURCE=Custom` + `BIOMNI_CUSTOM_BASE_URL` + `BIOMNI_CUSTOM_API_KEY` + `BIOMNI_LLM_MODEL`。

> **轻量冷启动与可选配置**：
> - 默认 `BIOMNI_LOAD_DATALAKE=false`，启动时不下载上游 ~14 GB 数据湖，直接上传 CSV/TSV/计数矩阵即可使用（如需启用全量数据湖可设为 `true`）。
> - 可通过 `BIOMNI_MAX_GENERATE_CALLS=20` 调节单轮最大推理步数，通过 `BIOMNI_EXECUTOR_R_DOCKERFILE=docker/standalone/Dockerfile.executor-r-omics` 切换包含 `DESeq2` / `edgeR` / `limma` 的 Bioconductor R 执行器，并通过 `BIOMNI_MCP_SERVERS` 注册外部 stdio MCP 工具（详见 [`services/mcp_registry.py`](services/mcp_registry.py)）。

### 2. 构建并启动服务

```bash
docker compose up --build -d
```

首次构建会自动编译前端静态资源（多阶段 Node 构建）以及后端与 Python/R 隔离执行器镜像。检查服务状态与健康检查：

```bash
docker compose ps
curl --fail http://127.0.0.1:18002/health
```

### 3. 访问与停止

- **浏览器访问**：`http://127.0.0.1:18002/app/`（注册或使用 `.env` 中配置的本地账号登录；仓库内自带最小测试数据 [`examples/rna_seq_mini/`](examples/rna_seq_mini/README.md) 可直接上传体验）。
- **端到端烟测**（可选）：`python3 scripts/smoke_dev_stack.py`
- **停止服务**：`docker compose down`（持久化数据保存在 Docker 命名卷中；如需清空全部数据可使用 `docker compose down -v`）。

> 本项目默认绑定 `127.0.0.1:18002`（可通过 `.env` 中的 `BIOMNI_BIND_HOST` 与 `BIOMNI_DEV_PORT` 调整）。当前定位为单用户/可信局域网研究工作台，**请勿直接暴露至公网**。

---

## 核心特性与工程边界

- **自然交互与拒绝猜测**：无需强制填写繁琐的分组表单；智能体先读取输入文件，遇到缺失分组或关键混杂时给出简洁追问，并在完全混杂时诚实降级为描述性统计，不伪造调整后的 p 值或 FDR。
- **执行隔离与可靠取消**：Executor 默认配置容器级资源限制（**2 CPU / 3 GiB / 128 PID**、并发上限 2、磁盘余量预检），取消或超时会强杀整个进程组并持久化停止证明（Durable Stop Proof）。
- **可追溯与可复现**：每次运行记录技能选择哈希、环境指纹与实际产物内容哈希；已封存报告固定绑定具体运行 ID，支持导出校验通过的分析卷宗 ZIP。
- **当前成熟度边界**：
  - 属于可运行的开发/研究工作台，不是已通过多租户安全审计的公网 SaaS 平台。
  - 持久化存储使用 SQLite 原生 `user_version` 管理 schema。
  - 若使用本机预构建镜像与 14 GB 只读数据湖进行日常开发，请使用 [`deploy/compose.dev.yml`](deploy/compose.dev.yml)（详见 [`deploy/README.md`](deploy/README.md)）。

---

## 目录结构

| 路径 | 说明 |
| --- | --- |
| [`services/fusion_web/`](services/fusion_web/) | React 19 / Vite / Zustand 前端工作台与 Vitest 测试 |
| [`services/fusion_api/`](services/fusion_api/) | FastAPI 控制面（认证、会话、SQLite、SSE、产物对账与报告导出） |
| [`services/biomni_runtime/`](services/biomni_runtime/) | Biomni A1 运行时包装、执行桥接与运行溯源 |
| [`services/executor/`](services/executor/) | Python / Bash / R 隔离执行服务与资源配额保护 |
| [`biomni/`](biomni/) | 上游 Biomni A1 智能体内核、适配层、治理契约与报告模块 |
| [`docker/standalone/`](docker/standalone/) | 面向外部用户的从零构建 Dockerfile 与依赖清单 |
| [`deploy/`](deploy/) | 本机复用预构建镜像与数据湖的开发编排（`compose.dev.yml`） |
| [`tests/`](tests/) | 离线 Python 单元测试与回归套件 |
| [`docs/`](docs/README.md) | 架构契约、验收报告索引与历史调研归档 |

---

## 本地测试（离线门禁）

```bash
# Python 离线测试（不依赖真实模型与 Docker）
BIOMNI_FUSION_DB_PATH='' .venv/bin/python -m pytest -q

# 前端测试、类型检查与构建
npm --prefix services/fusion_web test
npm --prefix services/fusion_web run typecheck
npm --prefix services/fusion_web run build
```

---

## 致谢与许可

- 本项目包含来自斯坦福 [Biomni](https://github.com/snap-stanford/Biomni) 项目的上游软件，保留其原始署名与 Apache-2.0 许可证，详见 [`LICENSE`](LICENSE) 和 [`NOTICE`](NOTICE)。
- 若启用或接入上游外部数据湖，请注意部分数据集仅限非商业学术用途，商用前需完成独立合规审查，详见 [`license_info.md`](license_info.md) 与[品牌边界说明](docs/product-rebrand-2026-10-19.md)。
