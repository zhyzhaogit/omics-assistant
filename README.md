# 组学助手 · Omics Assistant

组学助手是一个可复现组学分析工作台。用户提交数据文件和需求后，系统负责检查输入、补问关键缺失信息、规划与执行分析，并交付结果、图表和可追溯的执行记录。

项目方向是支持多种组学与通用数据分析；bulk RNA-seq 只是当前最完整、最容易验证的首个测试场景，不代表产品边界。

代码仓库：[zhyzhaogit/omics-assistant](https://github.com/zhyzhaogit/omics-assistant)。

产品品牌与上游依赖分开管理：上游 Biomni A1 的署名和许可证保留，已有配置键、存储 ID、部署身份及历史记录不因改名而重写。详见 [NOTICE](NOTICE) 和[品牌调整边界](docs/product-rebrand-2026-10-19.md)。

## 当前架构

```text
React / Vite Web
    → Fusion FastAPI（会话、运行、上传、事件、结果归档）
    → Biomni A1 Runtime（任务理解、对话与工具决策）
    → Executor / R-base Executor（隔离代码执行）
```

主要路径：

- `services/fusion_web/`：Web 界面与前端测试
- `services/fusion_api/`：Fusion API、运行状态和 SQLite 持久化
- `services/biomni_runtime/`：A1 运行时服务
- `services/executor/`：Python、Bash、R 执行边界
- `biomni/agent/`：A1、runtime adapter 和客户端
- `tests/`：离线 Python 测试
- `deploy/compose.dev.yml`：本地开发栈
- `.runtime/`：本地数据库、工作区和运行产物（不应提交）

## 手动启动与停止

开发栈不会自动重启（Compose 服务均为 `restart: "no"`）。Compose 设置了 `pull_policy: never`，因此启动前必须已有 `local/biomni-*` 开发镜像。首次使用还需创建运行目录，并按 `.env.example` 配置模型凭据；不要提交 `.env`。

已有 `:latest` 预构建镜像后，先构建三个开发专用 stdlib 修复层（首次下载已锁定的
Python 包，之后可复用构建缓存）。不升级 Python/科学依赖，也不覆盖旧标签：

```bash
for image in executor executor-r-base runtime; do
  docker build --pull=false --build-arg BASE_IMAGE="local/biomni-$image:latest" \
    -t "local/biomni-$image:stdlib-py31113-v1" -f docker/Dockerfile.python-stdlib . || exit 1
done
```

这些开发镜像自带 Python 3.11.13 标准库，不需要宿主机的 Python 3.12 `unittest`。
此步骤只构建镜像，不启动服务。外部完整基础镜像的从零构建仍不在本仓库内。

```bash
mkdir -p .runtime/workspace .runtime/db .runtime/environment
cp -n .env.example .env  # 仅首次创建；保留已有配置，编辑本地密码和模型凭据

cd services/fusion_web
npm ci
npm run build
cd ../..

docker compose -f deploy/compose.dev.yml up -d
docker compose -f deploy/compose.dev.yml ps
curl --fail http://127.0.0.1:18002/health

# 记录实际运行镜像 ID 和依赖版本；不向运行时开放 Docker socket。
.venv/bin/python scripts/capture_dev_environment.py \
  --output .runtime/environment/inventory.json
```

默认本机访问 `http://127.0.0.1:18002/app/`；局域网访问使用 `http://<主机局域网IP>:18002/app/`。若 `.env` 设置了 `BIOMNI_DEV_PORT`，请使用该端口。仅在可信局域网开放访问。停止整个开发栈：

```bash
docker compose -f deploy/compose.dev.yml down
```

## 输入、技能与执行边界

- 直接上传数据并描述需求，不必先填写分组表单。智能体先读取文件，只有关键
  信息不明确时才澄清；有依据的分析设计与“用户已确认”仍是不同事实，未执行
  的科学门禁保持 `NOT_RUN`。
- 技能库目前是只读方法文档，不代表所引用脚本、依赖或商业许可已经就绪。
  `python scripts/install_skills.py --audit .runtime/know_how` 可只读检查哈希和
  本地引用；加 `--strict-references` 会在缺少安装文件时返回非零。安装不会
  删除无关文档或覆盖不同内容；更新请先安装到独立目录审核。
- 每个 Executor 默认服务预算为 **2 CPU / 3 GiB / 128 PID**、最多 **2** 个
  并发执行，执行前要求工作区文件系统至少剩余 **256 MiB**；参数见
  `.env.example`。这些是服务保护和磁盘预检，不是逐任务硬磁盘配额，也不是
  多租户沙箱。无法证明已停止的执行继续占用名额，不会静默降级到宿主机。
- 每次运行保存实际技能选择哈希与可获得的环境身份。镜像信息来自带采集时间
  的管理员清单（不是每次运行现场证明）；镜像或依赖变化后须重新采集，缺失
  信息明确为 `not_reported`。清单和数据一样只留在 `.runtime/`，不提交 Git。

## 测试

```bash
BIOMNI_FUSION_DB_PATH='' .venv/bin/python -m pytest -q
cd services/fusion_web
npm test
npm run typecheck
npm run build
```

需要真实服务或模型的 smoke/live 测试不属于默认离线门禁；运行前应确认开发栈、凭据和外部依赖均可用。

真实模型、浏览器操作和独立科学核对的已执行记录见 [2026-10-08 验收报告](docs/live-acceptance-2026-10-08.md)，包含发现的缺陷、修复和未证明的边界。

进一步的公开真实 RNA-seq / 代谢组数据验收见 [2026-10-09 报告](docs/real-data-acceptance-2026-10-09.md)；获取、预声明子集和独立结果检查命令见 [公开数据验收脚本](scripts/acceptance/README.md)。

用户确认设计绑定、错误填写重试和待办收尾的后续修复见 [确认设计验收](docs/confirmed-design-acceptance-2026-10-09.md)，包含真实模型、独立复现及尚未保证的文字准确性边界。

中性工作入口、讨论/执行分界及待办收尾修复见 [2026-10-11 验收记录](docs/conversation-boundary-acceptance-2026-10-11.md)，包含修复前失败、真实浏览器复测和未证明的安全边界。

执行中断、服务重启与停止确认的修复见 [重启恢复验收](docs/restart-recovery-acceptance-2026-10-11.md)，包含真实进程中断及未完成的热重载清理边界。

后续执行器优雅关闭、热重载清理与跨层停止证明修复见 [执行器生命周期验收](docs/executor-lifecycle-acceptance-2026-10-11.md)，包含真实进程组检查、未确认停止的持久占用及不跨进程保存的证明边界。

停止证明跨重启持久化与回执严格校验见 [持久停止证明验收](docs/executor-durable-proof-acceptance-2026-10-11.md)，包含 14 个隔离 Python/R 服务场景、私有日志权限及 SIGKILL 后仍未确认的边界。

SQLite 原子版本升级、错误数据库拒绝和并发/崩溃回滚见 [schema 版本验收](docs/sqlite-schema-acceptance-2026-10-11.md)；仅使用临时数据库测试，未升级真实用户库。

开发镜像 stdlib 修复、断网合成任务与依赖版本核对见 [镜像验收](docs/dev-image-stdlib-acceptance-2026-10-11.md)；旧镜像与生产配置未替换。

分析证据、报告、签署与 ZIP 的运行身份绑定见 [运行级证据验收](docs/run-evidence-acceptance-2026-10-11.md)；后续讨论或输入变更不重写已封存报告，未封存的历史运行不自动回填。

ToolUniverse 的可选工具来源接入见 [Executor helper 与边界](docs/tooluniverse-integration.md)；真实公开查询另有[独立验收记录](docs/tooluniverse-live-acceptance-2026-10-15.md)。当前仅在管理员显式配置时由 Executor 暴露固定的公开 UniProt helper，不会自动启用或上传用户文件。

直接对话入口、技能文档审计、运行来源快照与执行容量保护见 [2026-10-20 验收记录](docs/workflow-hardening-acceptance-2026-10-20.md)，包含真实 RNA/代谢组、断网脚本复现、浏览器与停止测试。

## 当前成熟度与限制

这是可运行的开发版本，不是已经证明可安全多租户部署的生产平台。

- bulk RNA-seq 已有较完整的输入检查和确定性校验；其他组学目前多为识别、通用执行与结果交付，模态专属门禁可能明确记录为 `NOT_RUN`。
- `modality_hint`、`comparison_hint` 等仅是待确认提示；智能体不得据此猜测分组、配对、批次或物种，也不应把所有矩阵套入 RNA-seq 流程。
- 取消操作区分“请求已接受”和“执行已结束”，未确认结束时仍保持活动状态；取消或硬超时会终止受控进程组，持久 Python worker 的内存变量重置后需重新加载。容量淘汰或 worker 异常死亡也会明确报告重置。
- Fusion 重启或运行流中断后请求停止原运行，不静默重新分析；没有终止确认时继续占用会话并拒绝并行提交，页面刷新恢复停止按钮。开发 Executor 使用工作区外的独立持久证明卷，已确认取消和优雅关闭事实可跨重启恢复；SIGKILL 时未确认的任务仍可能保持占用，不自动接管或重放。停止时不要用 `down -v` 删除证明卷；未配置持久日志的宿主机执行模式不具备该恢复保证。
- 结果按运行和内容哈希归档，不覆盖此前下载；统计摘要不能替代完整方法溯源，当前生成的统计结论仍标为 `provisional`。
- 已发布报告固定绑定具体运行；当前输入设计与历史分析证据分开展示。报告/导出可指定 `run_id`，签署必须指定；运行失败、输入漂移或证据未封存时不伪造报告。ZIP 只导出该运行哈希校验通过的产物，超过 100 MiB 明确拒绝。
- Fusion 使用 SQLite 原生 `user_version` 管理 schema；支持未版本化旧库一次性原子升级到 v1，拒绝不兼容和未来版本。实际部署升级前需要完整备份；后续结构变更须增加明确升级步骤和回滚测试，不手工修改版本号绕过校验。
- Executor 提供开发环境下的进程隔离、服务级资源限制与并发准入，但尚无逐任务硬配额、生产级多用户隔离或安全沙箱证明。
- 数据湖与上游 `biomni/` 属外部资产，许可审计完成前不能默认视为可商用内容。

开发时优先保证科学事实、执行状态和结果来源真实，再扩展新的组学模板或展示功能。
