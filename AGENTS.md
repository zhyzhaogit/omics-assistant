# 组学助手 / Omics Assistant 工程原则

本条约束在本仓库工作的所有 AI 编码助手（OpenCode、Cursor、Claude Code、Codex、
Windsurf 等），对人类贡献者同样适用。

1. 不保留向后兼容。过时的直接删，别加兼容层、别写 migration、别留
   fallback。
2. 选能满足当前需求的最简单实现。不要预防性抽象，不要多此一举的配置层。
3. 系统分层长。先跑通一个最小的端到端版本，再往上加东西。绝不为了未完成
   的复杂度拆掉能跑的东西。
4. 组件保持模块化，关注点分离。
5. 优先用成熟的、有人维护的库。没有明确理由别自己重写。
6. 先翻项目里已有的依赖能做什么，再考虑加新包或自己写。别上来就假设库里
   没有。
7. 架构决策往长了做。不接受"先这样以后再换"的临时方案。
8. 先看成熟产品怎么解决同一个问题，用已验证的模式，别从零发明。

## 本仓库注解

- portable 基线是正在运行的生产。legacy-shadow 栈与新旧协议适配层是有
  移除条件的桥：生产切换完成并验证后整栈删除，在此之前不得拆除（这是
  第 1 条的边界，也是第 3 条的实例）。
- 第 1 条的 migration 指兼容性迁移层；数据库 schema 迁移不在其列，产品
  接入真实用户前需引入 schema 迁移工具。
- 数据湖与上游 `biomni/` 是外部资产：只读使用，许可审计通过前不得视为
  可商用资产。

## 常用命令

```bash
# 从 uv.lock 准备项目测试环境。离线测试显式置空数据库路径，避免写入开发库。
uv sync --frozen --no-install-project --only-group dev
BIOMNI_FUSION_DB_PATH='' .venv/bin/python -m pytest -q

# 单个文件 / 单个用例
BIOMNI_FUSION_DB_PATH='' .venv/bin/python -m pytest tests/test_fusion_api_auth.py -q
BIOMNI_FUSION_DB_PATH='' .venv/bin/python -m pytest tests/test_executor_service.py -k cancel -q

# live 测试：需开发栈运行在 127.0.0.1:18002
pytest -m live

# Lint / 格式（ruff line-length 120，配置在 pyproject.toml）
ruff check . && ruff format --check .

# 前端（vitest；类型检查独立于构建）
npm --prefix services/fusion_web run typecheck
npm --prefix services/fusion_web test
npm --prefix services/fusion_web run build

# 开发栈（需 .env 与本地 local/biomni-* 镜像，见下节）
docker compose -f deploy/compose.dev.yml up -d
curl --fail http://127.0.0.1:18002/health
python3 scripts/smoke_dev_stack.py             # 注册→会话→上传→聊天→登出全流程
docker compose -f deploy/compose.dev.yml down  # 只停开发栈；不要用 down -v

# 前端 HMR（容器内不热载前端；宿主机跑 Vite 代理到开发栈）
VITE_BIOMNI_API_TARGET=http://127.0.0.1:18002 npm --prefix services/fusion_web run dev

# 领域评测（改模型/prompt/agent 管线后必跑）
python3 scripts/eval_domain.py --selftest      # 只评 fixture，不需模型
python3 scripts/eval_domain.py                 # 完整 live 运行

# 备份 .runtime（改 schema/认证/存储前必做）
python3 scripts/backup_dev.py --dry-run && python3 scripts/backup_dev.py
```

没有本地自动提交门禁时：质量门禁全在本地与 GitHub Actions CI（`pytest`、`ruff check . && ruff format --check .`、前端 `typecheck`/`test`/`build`、Compose 校验、pre-commit），提交前自己跑全。pre-commit 会拦截向 main 的直接提交（no-commit-to-branch），并强制 ruff + biome-format + 私钥检测。

## 架构速览

v3 的前端、控制面、智能体和执行器由独立模块组成。`docker-compose.yml` 与 `deploy/compose.dev.yml` 使用 `app-net`、内部 `executor-net` 和代理专用 `egress-net`。

```
fusion_web (React/Vite SPA, zustand, 4-theme Paper/Clinical Slate × Light/Dark)
  → fusion_api      :8002 → 宿主 18002   [app-net, non-root] 会话/运行/上传/SSE/产物归档/SQLite v7/认证/Protocols/卷宗
  → agent_runtime   :8001                [app-net + executor-net, non-root] 原生 Tool-Calling 智能体（`native_agent/`）+ 单向受控 executor-proxy 桥
  → executor        :8010 (+r-base :8011) [executor-net only] 隔离的 Python/Bash/R 代码执行与只读 /metrics
```

- `services/fusion_api/app/main.py` 是控制面核心（约 1500 行）：REST + SSE、
  认证（`auth.py`，session/CSRF 只存 SHA-256 哈希）、SQLite 持久化
  （`storage.py`）、工作区产物对账（`projections.py`）、治理管线
  （`governance_pipeline.py`）、强类型路由依赖（`deps.py` 的 `FusionAppDeps`），
  以及拆分为聚焦模块的 `routers/`（`sessions`、`projects`、`files`、`governance`、
  `runs`、`compute`、`protocols`、`session_tools`、`project_files`、`preflight`、
  `skills`、`preferences`）与外置脚本目录 `protocol_catalog/`。
- `services/fusion_api/app/run_context.py` 绑定运行输入、用户技能和有权限的科研记忆。
- `services/fusion_api/app/run_execution.py` 统一处理新对话和审批恢复的事件消费、产物校验与终态提交。
- `services/agent_runtime/app/main.py`（Compose 服务名 `biomni-runtime`）：每 session 一个 `RuntimeSession`，
  默认且无条件通过 `services/agent_runtime/app/native_agent/`
  （`NativeAgentAdapter`、`SkillRegistry`、`SqliteCheckpointSaver`）运行
  LangGraph 原生结构化 Tool-Calling 引擎与 L1/L2/L3 渐进式 Skill 加载；
  取消语义区分 accepted/terminated/namespace_reset。
- `services/executor/`：进程组隔离执行；`profiles.py` 定义执行 profile
  （默认 python，R 走 r-base profile）。持久 Python worker 被取消/超时后
  namespace 重置，内存变量需重新加载。
- `omics_assistant/agent/`：运行时共享原语（`context_budget.py`、`events.py`、
  `executor_client.py`、`failure_tracker.py`、`plan_approval.py`、
  `runtime_client.py`、`runtime_factory.py`）。
- **事件契约**：`docs/architecture/fusion-event-contracts.md` 是前后端控制面
  的权威契约（TaskStatus union、TodoWritePayload、plan approval 状态机）。
  改事件协议先改这份文档，再动两端。
- SQLite schema 用原生 `user_version` 管理，不手工改版本号绕过校验。

## 开发栈要点

以下约束适用于 `deploy/compose.dev.yml`。独立发行栈使用根目录 `docker-compose.yml` 和命名卷，启动与升级见 `README.md` 和 `DETAILS.md`。

- Compose `pull_policy: never`：必须已有本地 `local/biomni-*` 镜像（compose
  引用 `stdlib-py31113-v1` 修复层标签）；不要 pull 或 build（涉及 14 GB 数据
  湖，不在本仓库内）。栈 `restart: "no"`，不会自动拉起。
- `.env` 必需（compose 无后备本地密码，绝不提交）：`cp -n .env.example .env`。
  executor 容器不接收 `.env` 和 fusion 数据库，只看得到工作区与只读数据湖。
- 后端热重载：`omics_assistant/` 与 `services/` 只读 bind-mount 进容器，uvicorn
  `--reload` 监视，改 Python 即时生效。前端不是——容器只挂载
  `services/fusion_web/dist`，改前端后要么宿主机跑 Vite dev，要么
  `npm run build`。
- `.runtime/`（db + workspace）是唯一持久开发状态，不提交 Git。停止栈时
  不要 `down -v`（会删掉 executor 的持久停止证明卷）。
- `docker-compose.fusion.yml` 是 legacy-shadow 兼容栈，默认不启动，不能与
  portable 栈并行（见"本仓库注解"第一条）。
- 产品品牌是组学助手 / Omics Assistant；镜像、服务、配置、卷名是运维身份，
  不随品牌改名重写（详见 `docs/product-rebrand-2026-10-19.md`）。

## 测试约定

- `pytest.ini` 默认 `-ra -m "not live"`：默认门禁必须完全离线；依赖真实栈/
  浏览器/模型的用例标 `@pytest.mark.live`（浏览器 e2e 另有 `e2e` 标记）。
  `-ra` 让 skip 原因可见，防止缺可选依赖假装通过。
- `tests/conftest.py` 已做密封环境（auth disabled、内存 SQLite 存储后端），
  避免根目录 `.env` 泄漏进测试。
- 前端测试是 `services/fusion_web/src/**/*.test.ts`（vitest + Testing
  Library）。
- 改动 API/运行时/UI 行为后，先跑最小的相关 Python 与前端检查，再跑全量；
  推荐顺序 ruff → typecheck → test。

## 杂项

- 仓库根目录的 PNG 截图与设计 MD 多为历史调试产物（`*.png` 已 gitignore）；
  活文档在 `docs/` 与 `README.md`。
- 提交信息用 conventional 前缀：`fix:` / `feat:` / `docs:`（近期 git 历史的
  实际约定）。
- 本地 `CLAUDE.md`（未提交）是面向 Claude Code 的更深入架构笔记，内容与本
  文件对齐；OpenCode 不自动加载它，以本文件为准。
