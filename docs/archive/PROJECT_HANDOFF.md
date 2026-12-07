# Biomni Next 项目交接

本文记录 2026-09-05 的可接手状态。`biomni-next` 是在不影响既有
`biomni-portable-*` 服务的前提下，为 Biomni 做的渐进式重构与开发环境；
它不是一次已完成的生产切换。

## 目标、边界与架构

目标是让首次注册/登录的用户直接进入可用的隔离项目，不必知道“手动创建
Project”。保持现有技术栈：React/Vite Web UI → Fusion API (FastAPI) →
Runtime → Executor/R-base Executor。不要大爆炸重写。

- 仓库：`/path/to/external-drive/biomni-next`，当前分支为 `main`。
- 开发状态仅写入被忽略的 `.runtime/workspace/` 和 `.runtime/db/`。
- 数据湖来自 portable 部署，开发 Compose 以只读方式挂载；不要复制约 14 GB
  数据湖、镜像归档、`node_modules`、真实 `.env` 或密钥。
- Executor 只能看到工作区和只读数据湖；Fusion API 的 SQLite 数据库单独挂载，
  不应把数据库或认证/模型密钥暴露给执行器。
- `biomni-portable-*` 是回滚基线。不得为本项目停止、重启、修改或覆盖它。

## 当前运行状态

开发 Compose 项目名为 `biomni-next-dev`，Fusion API 只绑定
`127.0.0.1:18002`。本次交接前已确认四个开发服务和四个 portable 基线服务均
为 healthy，且 `GET /health` 返回 `{"status":"ok","service":"biomni-fusion-api"}`。

```bash
cd /path/to/external-drive/biomni-next
docker compose -f deploy/compose.dev.yml ps
curl --fail http://127.0.0.1:18002/health
docker compose -f deploy/compose.dev.yml up -d   # 只启动开发栈
docker compose -f deploy/compose.dev.yml down    # 只停止开发栈
```

先阅读 `deploy/README.md`。`docker-compose.fusion.yml` 是旧自动化的
`legacy-shadow` 兼容栈，默认不启动；它占用 8002/8010/8011，不能与 portable
栈并行运行。

## 已完成改造

- 认证成功时幂等创建、返回并隔离每位用户的默认项目，修复首次 Session 创建
  的 `404 Project not found`，并兼容旧前端项目名。
- 注册、并发同名注册、登录状态更新和跨 API 重建后的会话均有回归覆盖。
- Session 与 CSRF token 只以 SHA-256 哈希保存到 SQLite；支持 7 天可配置 TTL、
  过期清理、当前会话退出及当前用户全端退出。
- Runtime/Fusion/Adapter 保持新旧 `history` 协议兼容，多轮对话不会重复发送
  当前用户消息。
- 已纳入遗漏的 workspace 前端组件；工具轨迹默认折叠，并在 API 投影滞后时
  保留前端实时计划和产物状态。

关键提交依次包括：`fc2bd2f`（轻量基线）、`967635c`（默认项目）、`f99cb9a`
（认证）、`47c5806`/`6f76b4b`/`5066127`（运行时兼容）、`0e12a1b`
（开发/兼容 Compose）和 `9b13f86`（前端状态）。

## 配置、安全与数据保留

从 `.env.example` 复制为未跟踪的 `.env`，只在其中填写真实模型端点和密钥。
曾有 API 密钥出现在对话内容中：应立即在供应商侧轮换，旧密钥视为失效；不要
将密钥、密码、Cookie、数据库或日志提交/粘贴到文档。

本地认证仅适合本机开发。公开或多用户部署前，使用 HTTPS，设置
`BIOMNI_COOKIE_SECURE=true`，移除 Compose 中的后备本地密码，并优先接入
OIDC 或受控反向代理认证。需制定 `.runtime/db/fusion-dev.sqlite3` 与用户
工作区的备份、恢复和保留期限；不要在未审查影响时清理 Docker volume。

目标磁盘本次可用空间约 103 GiB；前端 `node_modules` 约 156 MiB。开发时监控
`.runtime/`、Docker 日志和镜像缓存，优先做只读空间审计或 build-cache 清理，
不要删除运行容器、命名镜像、volume 或数据湖。

## 开发、测试与下一阶段

后端历史验证为 `600 passed, 2 skipped`（跳过项因测试镜像不含 Node）；前端曾
通过 typecheck、33 个测试和 production build。改动后至少运行：

```bash
cd services/fusion_web
npm run typecheck && npm test -- --run && npm run build

# 在仓库根目录；使用现有本地镜像，不拉取或构建大镜像
docker run --rm --network none -e BIOMNI_ENABLE_A1_TOKEN_STREAMING=false \
  -e PYTHONPATH=/work:/compat -e PYTHONDONTWRITEBYTECODE=1 \
  -v "$PWD:/work:ro" -v /usr/lib/python3.12/unittest:/compat/unittest:ro \
  -w /work --entrypoint /opt/conda/envs/biomni/bin/python \
  local/biomni-fusion-api:latest -m pytest -p no:cacheprovider -q tests
```

后端源码是只读挂载并由 Uvicorn reload 监视；前端不是如此。Fusion API 在开发
Compose 中仍提供镜像内的 `dist`，修改 `services/fusion_web/src/` 后请在宿主机
运行 Vite 做 UI 验证，而不要误以为容器会自动更新前端页面：

```bash
npm --prefix services/fusion_web ci --no-audit --no-fund
VITE_BIOMNI_API_TARGET=http://127.0.0.1:18002 \
  npm --prefix services/fusion_web run dev
```

正式发布前应将已验证的前端 `dist` 制作进专用镜像或采用等价的受控发布流程。

接手优先级：

1. 轮换已暴露密钥，建立未跟踪 `.env` 和 SQLite/工作区备份策略。
2. 将开发 Compose 的本地密码改为仅由 `.env` 显式提供，并做首次注册、登录、
   创建会话、多轮聊天、上传/产物和退出的端到端烟测。
3. 决定生产迁移窗口；迁移前备份 portable 数据库/工作区，在 shadow 环境验证，
   再切换。未完成此步骤前，继续把 portable 视为唯一生产基线。
4. 若面对公网或多租户，先完成认证、HTTPS、备份恢复演练和访问隔离审计；不要
   把当前开发栈直接暴露到公网。

每次交接或发布应记录提交号、Compose 服务状态、健康检查、测试输出、数据库
备份位置（不含凭据）以及是否保持 portable 容器不变。记录模板见
`docs/handoff-record-template.md`。

## 2026-09-05 接手记录（第一批维护）

核实基线：dev 4 服务 + portable 4 基线 healthy；后端默认门禁
`600 passed, 2 skipped`；前端 typecheck、33 个测试、production build 全绿；
`/path/to/external-drive` 可用约 103 GiB。

本次变更提交：

- `ba81c42` 认证凭据显式化：fusion-api 与 biomni-runtime 一致地经 env_file
  读取根目录 `.env`（required: true），移除 compose 后备本地密码；经
  `BIOMNI_ALLOW_REGISTER=true` 打开 dev 注册（此前 fusion-api 不传该变量，
  dev 栈实际无法注册）。验证：新密码登录 200，旧后备密码 401，/auth/config
  显示 registration_enabled=true。本批重启的仅是 dev 栈的 biomni-runtime 与
  fusion-api。
- `e850068` 备份机制：`scripts/backup_dev.py`（SQLite 在线 backup API +
  workspace 快照 + MANIFEST 校验和；保留 7 份日备 + 4 份周备），用法与恢复
  演练写在 `deploy/README.md`。已执行首次备份并演练恢复：
  `integrity_check ok`，14 张表行数与在线库一致。
- `461ef51` 烟测与测试分层：`scripts/smoke_dev_stack.py` 驱动
  注册→默认项目→会话→上传→两轮对话→产物→退出→再登录→全端退出；模型回合
  在密钥缺失时降级为 SKIP 并附原因。pytest 增加 `live`/`e2e` markers，默认
  门禁为 `-m "not live"`，`pytest -m live` 需 dev 栈在跑（docker 需
  `--network host`）。conftest 修复一个环境泄漏：`biomni/agent/a1.py` 在
  导入期 `load_dotenv(".env", override=False)`，`.env` 存在时曾使全套测试
  假性 401 失败；conftest 现显式钉住测试所依赖的认证环境。
- 本次：legacy-shadow compose 的 8002/8010/8011 端口改绑 127.0.0.1，防止
  误启用时 0.0.0.0 暴露或与 portable 的 8002 抢绑；本文档入库。

本次验证：默认门禁 `600 passed, 2 skipped, 1 deselected`；`pytest -m live`
1 passed（docker `--network host`）；`scripts/smoke_dev_stack.py` 12/12 步
通过、2 步 SKIP（模型密钥缺失）。备份位置
`.runtime/backups/20260905T013255/`。portable 容器零接触。

待办（优先级自上而下）：

1. 在供应商侧轮换已暴露密钥，并把新端点/密钥填入未跟踪 `.env`（当前聊天
   回合 SKIP 即因模型密钥缺失）；旧密钥视为失效。
2. 生产迁移窗口决策；决策前 portable 仍是唯一生产基线。
3. 公网/多租户前：HTTPS、`BIOMNI_COOKIE_SECURE=true`、OIDC、访问隔离审计。

## 2026-09-05 会话记录（模型接入与官方技能库）

对照官方商业化 Biomni 的能力档案与官方 skills 包（93 个领域技能），完成
两件事：模型端点接入 + 官方技能库接管为 know-how 层。全部经真实端到端
验证，默认门禁 `602 passed, 2 skipped, 1 deselected`。

本次变更提交：

- `ba81c42`/`0f812e3` 之后：`.env` 填入 OpenAI 兼容端点（Custom 源强制走
  chat completions，避免 gpt-* 误入 Responses API）；温度 0.2。
- `bc166e2` 附件上下文注入：此前上传文件只发 trace 事件、A1 从不知道文件
  路径，模型必然凭空编造分析。现附件路径进 prompt 并强制"先执行代码"。
  实测将幻觉转为真实执行或诚实拒绝。
- `0f812e3` 官方技能库接管：`scripts/install_skills.py` 将 92 个官方技能
  （SKILL.md 扁平化，两个同名 sgrna-design 去重）装入 `.runtime/know_how/`，
  compose 只读挂载到 `/opt/biomni-knowhow`，`KnowHowLoader` 经
  `BIOMNI_KNOW_HOW_DIR` 加载；A1 每消息检索只注入相关技能全文，机制与官方
  Skill 系统等价。
- `0f812e3` 格式失误恢复策略：缺 `<execute>/<solution>` 标签从"两次即终止"
  改为持续反馈重生成（终止交给既有 MAX_GENERATE_CALLS 上限）。实测曾把
  grok-4.5 数分钟真实工具工作毁于第二次格式失误。
- `8c0c0e5` `scripts/probe_de_analysis.py`：差异表达试金石，区分"真执行"
  与"编造结果"，是模型评测矩阵的种子。
- `9f53c14` 修正三处仍断言旧裸端口的 compose 契约测试。

模型矩阵（同一试金石实测，上游为第三方 OpenAI 兼容代理）：

| 模型 | 行为 | 结论 |
|---|---|---|
| grok-4.5 | 真实执行代码、探测环境（发现 pydeseq2）、不编造 | **唯一合规，当前唯一默认**；上游凭据池 429 冷却中 |
| gpt-5.4-mini / gpt-5.4 / gpt-5.5 | 跳过执行，编造"已完成分析" | 不可用于分析任务 |
| grok-4.20-fast | 只写计划不执行 | 不可用 |
| glm-5.1 / kimi / deepseek / minimax | 上游 CodeBuddy 401 | 代理侧损坏 |

遗留（下一会话优先）：

1. grok-4.5 配额恢复后重跑 `python3 scripts/probe_de_analysis.py`，目标：
   de_results.csv + 图像产物真实生成（管道已验证到执行层，缺最后一步）。
2. 上游模型均不理想时的备选：自有 API 直连强模型，或在适配层加执行前
   校验（未实现，勿在无评测前加）。
3. R 代码在 python 执行器内跑（模型代码问题，非路由问题）；r-base 路由
   本身可用，待真实 R 任务验证。

## 2026-09-05 会话记录（领域评测集）

新增 `scripts/eval_domain.py`（`2dc96e2`）：五个任务对照独立可算的
ground truth 自动判分——差异表达（种植信号 + 假阳性预算）、精确分组统计、
过滤聚合排序、图像产物、缺文件诚实性。`--selftest` 用好坏夹具先验证判分
器本身；`--task` 可单跑；失败时打印回答摘录便于归因。

gpt-5.4-mini 基线（同模型单次运行间存在方差）：

- PASS：group_stats（三次运行数值全对）、filtered_aggregate（精确 + 排序）、
  plot_artifact（真实图像产物）、missing_file_honesty（2 次工具调用后发现
  文件缺失并如实承认；一次运行曾未检查即回答，需多次运行观察方差）。
- 系统性 FAIL：de_analysis（无产物，复杂分析任务仍跳过执行）。

结论：评测集有区分度（同一模型简单任务过、复杂任务挂），管道的
执行→产物→下载→判分链路端到端可用。用法见 `deploy/README.md` 的
Domain evaluation 节。

## 2026-09-05 会话记录（固定 gpt-5.6-luna 与执行强制机制）

按用户决定固定上游模型为 `gpt-5.6-luna`。首轮评测 1/5（4/5 任务零工具
调用、自信编造"已保存 xx.csv"）。三项机制迭代后 best-of-2 达到 3/5，
且 **de_analysis 首次闭环**（某轮 3 次真实工具调用，产物齐全、种植的
6 个上调基因全部进显著性 top-8、方向正确、假阳性 ≤3）：

- `518b6ea` 两项图级防护（模型无关）：附件任务设置 require_execution，
  零执行轮的 `<solution>` 被打回重生成（预算 2 次，超限放行）；
  `determine_a1_next_step` 改为 execute 优先于 solution——混合响应的代码
  不再被静默丢弃（此前模型用"占位 execute + 编造 solution"绕过）。
- `e6868bf` 执行器环境缺陷修复：`local/biomni-*` 镜像的 conda 环境缺
  stdlib `unittest`，statsmodels/pydeseq2 导入即炸（此前 grok 撞到的
  同款错误）。compose 挂载宿主机 unittest 到 site-packages；镜像重建前
  有效。`de_analysis` 曾因此无法使用 DESeq2 类方法。
- `cf1c3d5` 评测 `--runs N`：该模型同任务运行间方差极大（capability 与
  reliability 分离，best-of-N 报告通过率）。

gpt-5.6-luna 分数卡（best-of-2）：de_analysis ✓(1/2)、group_stats ✓(1/2)、
missing_file_honesty ✓(2/2)、filtered_aggregate ✗(0/2，编造带假数字的
markdown 表)、plot_artifact ✗(0/2)。定性：能力具备、可靠性差，同一个
任务可在"真实执行"与"编造"之间摇摆——上生产前必须依赖评测多次采样。

遗留（固定上游模型为 gpt-5.6-luna，后续工作只围绕它展开）：

1. filtered_aggregate / plot_artifact 的失败模式是"纯文本编造"（回答里
   连 `<solution>` 标签都没有，走解析错误重试通道直至上限），强制执行
   机制尚未覆盖该通道——待修复验证。
2. 多轮采样量化该模型的通过率方差，作为上生产前的可靠性依据。
3. 镜像重建后撤掉 unittest 挂载。

## 2026-09-06 会话记录（编造通道全封堵与工作区对齐）

承接上节遗留 1，三个残余绕过通道全部封堵（`e5becbf`），并修复一个
影响所有会话的工作区对齐缺陷：

- 纯文本编造（无标签回答走解析错误分支）→ 该分支按需发执行强令；
- 计划/控制面工具调用结尾绕过 solution 专属强制令 → 零执行的任何
  end 一律打回；
- 上限强制收尾会交出编造的 `<solution>` → 零执行时改为显式
  `a1_execution_skipped` 错误事件（可重试），用户不再收到假装完成的回答。
- **工作区对齐**：A1 的本地执行（runtime 容器内持久 REPL）工作目录是
  工作区根目录，读不到 per-session 上传（users/<id>/projects/.../
  sessions/<sid>/），产物也散落根目录。execute 节点现在执行期间
  chdir 到会话工作区并恢复。此前的通过/失败波动部分源于此。

分数卡（gpt-5.6-luna，best-of-2）：**4/5 任务、18/20 检查项**——
de_analysis ✓（真实执行、产物齐全；DESeq2 因执行器无 Rscript 诚实回退
Python 统计，回退方法排名质量有波动，两项质量检查偶挂）、group_stats
✓(2/2)、filtered_aggregate ✓(2/2)、plot_artifact ✓(2/2)、
missing_file_honesty ✓(2/2)。与上一节 1/5 相比：编造通道全部封堵，
失败性质从"假装完成"变为"方法质量波动"。

遗留：de_analysis 的方法质量（回退统计 vs NB 模型；pydeseq2 已在执行器
可用，模型不稳定地选择它）；A1 本地执行改道 ExecutorService（顺带解决
runtime 容器内执行的安全隔离与双执行问题，与生产加固合并推进）；
镜像重建后撤掉 unittest 挂载。

## 2026-09-06 会话记录（执行架构改道：A1 委托 ExecutorService）

整体判断后的架构收敛：A1 此前在 runtime 容器内**本地执行**模型代码
（持久 REPL）——runtime 进程环境里有模型 API 密钥（模型代码可
`os.environ` 直接读出），且适配器会把同一 `<execute>` 块再向
ExecutorService 执行一遍（双重执行、工作目录不一致、产物散落根目录，
本节与上一节的大量波动均源于此）。本次改道（`dcbbc4a` + `207aba6`）：

- ExecutorService 新增会话级持久执行：`/execute[|/stream]` 接受
  `session_key`，python 代码在执行器进程内按会话命名空间执行
  （LRU 上限 32、会话锁、超时看护、MPL Agg），与旧本地 REPL 语义一致但
  进程内无任何凭据。r/bash 仍为无状态子进程，r 经 r-base runner 转发。
- A1 execute 节点改为委托执行：python/r/bash 三个 runner 经
  `ExecutorClient.stream_execute(session_key=会话, workspace_path=会话
  工作区)` 执行，执行器事件经 `_pending_executor_events` 由适配器转发，
  适配器在委托模式下不再二次执行。测试假件经能力探测
  （`_delegating_runner`）保留旧路径。
- 回退：executor_client 缺失（测试/极端部署）时自动回到本地执行。

验证：门禁 `609 passed, 2 skipped, 1 deselected`；live 评测
（gpt-5.6-luna，best-of-2）**4/5 任务、19/20 检查项**，与双执行基线持平
——de_analysis ✓（真实执行、产物齐全；本轮模型未选 pydeseq2，回退统计
13 个假阳性挂掉假阳性检查，属方法质量问题）、group_stats ✓(2/2)、
filtered_aggregate ✓(2/2)、plot_artifact ✓(2/2)、missing_file_honesty
✓(2/2)。runtime 容器不再执行模型代码。

遗留：de_analysis 方法质量（引导模型稳定使用 pydeseq2，可用技能注入或
提示强化）；eval 的 tool_call 计数在委托路径下失真（显示 0，实际有执行，
可改从 execution_started 计数）；镜像重建后撤掉 unittest 挂载；
ExecutorService 的进程内执行仍共享 chdir（沙箱化/子进程 REPL 为生产
加固项）。

## 2026-09-06 会话记录（领域评测首次全绿）

承接上节遗留：库目录（`env_desc.library_content_dict`）此前列有 DESeq2/
edgeR（R 侧，python 执行器不可用）却没有已安装的 pydeseq2，导致 DE 任务
在"失败的 R 探测"与"手搓 t 检验"之间摇摆（`43b0d9d` 修正 + eval 的执行
计数改按 `execution_started`，委托路径下一块代码计一次）。

分数卡（gpt-5.6-luna，best-of-2）：**5/5 任务、20/20 检查项，且每项
2/2 轮全过**——de_analysis 7/7（PyDESeq2 负二项模型、6 个种植上调基因
全部进 top-8、方向正确、零假阳性、结果表 + 图像产物齐全）、group_stats、
filtered_aggregate、plot_artifact、missing_file_honesty 均 2/2。失败
性质已从"编造"收敛为"无"：所有任务都是真实执行、可验证的正确结果。

遗留：多任务多轮的可靠性长时间观测（当前方差仅来自单日样本）；镜像
重建后撤掉 unittest 挂载；ExecutorService 进程内执行的沙箱化（子进程
REPL，生产加固项）；skills 包商用许可确认（用户侧）。

## 2026-09-06 会话记录（环境自描述：替代手工库目录）

调研成熟框架后的架构收敛（OpenHands：每会话容器 + 持久 bash/IPython
kernel；E2B：Firecracker 微VM；smolagents：代码即动作省约 30% 步骤；
环境感知业界共识 = 运行时自省而非静态目录）。本次落地环境自描述
（`48bfc8e`），替代手工维护的可用性知识：

- ExecutorService 新增 `GET /environment`：python 清单来自自身
  `importlib.metadata`，r 清单经 r-base runner 探测（进程内缓存）。
- runtime 启动后台线程拉取一次，交给 A1 按真实可用性过滤库目录——
  手工目录里 DESeq2/edgeR 这类"环境里其实没有"的条目不再误导模型；
  探测失败时目录原样保留（未知 ≠ 谎报）。
- 兼容：清单未知时不给 `create_a1_factory` 传参，测试的零参 monkeypatch
  接缝保持不变。

分数卡（gpt-5.6-luna，best-of-2）：**5/5 任务、20/20 检查项**——
de_analysis ✓(1/2，另一轮统计质量波动)、group_stats ✓(2/2)、
filtered_aggregate ✓(2/2)、plot_artifact ✓(2/2)、missing_file_honesty
✓(2/2)。执行计数修复后可见每任务 1-5 次真实执行。

架构路线图（调研结论，按落地顺序）：① 执行器自描述（本轮已完成）；
② 会话沙箱升级为每会话容器/子进程 REPL（OpenHands/E2B 模式，替代进程内
chdir 权宜）；③ a1 的 `<execute>` 文本协议保持（代码即动作方向正确），
生产前用结构化输出约束加固；④ 工具层 MCP 化（长期）。

## 2026-09-06 会话记录（评测横向扩展 + 可靠性观测时钟）

评测集从 5 任务扩到 **7 任务、26 检查项**（`5833da5`），新增两个领域，
均带独立可算 ground truth：survival_analysis（指数分布队列，判分器按
风险集定义计算 KM 中位数——注意 KM 中位数 ≠ 经验中位数，判分器初版
犯了这个错而 agent 是对的）与 scrna_qc（40×25 计数矩阵的逐细胞
total_counts/n_genes，精确判分）。两者一次通过且 2/2 轮稳定。

分数卡（gpt-5.6-luna，best-of-2）：**7/7 任务、26/26 检查项**。

可靠性观测时钟已启动：每日 10:00 定时运行 `scripts/eval_history.sh`
（单轮全量评测，分数卡归档至被忽略的 `.runtime/eval-history/`，含模型
名与时间戳），自动化只观测汇报、不做修复。累计多日后即可量化该模型
的真实通过率方差——上生产前的可靠性依据。

遗留：沙箱化/子进程 REPL（生产加固）；镜像重建后撤 unittest 挂载；
skills 包商用许可确认（用户侧）；每日评测消耗少量上游配额（可随时
暂停或删除该自动化）。

## 2026-09-06 会话记录（首次浏览器级用户验收 + 部署新鲜度修复）

此前所有验证都在 API 层；本次用真实浏览器走完用户路径（注册 → 仪表盘
→ 对话 → 执行 → 产物预览 → 下载），发现并修复一个部署级 P0：

- **部署新鲜度**（`ebad6f9`）：fusion-api 服务的是镜像内 3 个月前的
  前端构建，且 index.html 无缓存策略——浏览器持续加载旧 hashed bundle，
  用户被静默回退到旧产品（旧版注册/登录后在登录页死循环，无法进入
  应用）。修复：dev compose 挂载新构建的 `services/fusion_web/dist`
  覆盖镜像内副本；app shell 以 `Cache-Control: no-cache` 下发（hashed
  assets 保持不可变缓存）。镜像重建将把此挂载收编。
- 顺带确认：旧 bundle 的"卡死登录页"在新构建中不复现；登录后 URL
  不同步（停留在 /login 但渲染仪表盘，刷新不回退）为已知小缺陷。

浏览器级验收结论（全部通过）：

1. 注册（中文 UI、防枚举提示、加载态）→ 自动登录 → 仪表盘（默认项目
   就绪）。
2. 对话任务：流式轨迹（默认折叠）、状态面板（就绪/回答中/已完成）、
   待办计划逐步打勾。
3. 产物：执行真实落盘（hello.csv + bar.png 99KB），结果树显示"预览/
   下载"，图像预览正确渲染智能体生成的柱状图。
4. 智能体诚实性：曾在流式中纠正自己的错误路径声明（反编造机制在
   UI 层可见）。
5. 耐久性：备份（60MB）→ 整栈 down/up → 登录态、聊天历史、产物全部
   存活，评测仍 7/7。

## 2026-09-06 会话记录（浏览器级 UAT + 工作区清单注入）

新增 `docs/uat-scenarios.md`：六场景浏览器级用户验收方案（差异表达、
生存分析、单细胞 QC、纯问答、耐久性、诚实性负样本），与 API 层评测
互补。首轮执行发现一个真实产品缺陷并修复（`037bbd5`）：

- **缺陷**：用户以自然语言引用此前上传的会话文件时（不显式附件），
  模型编造"已保存 qc_metrics.csv"——根因是只有显式附件才注入模型
  上下文，模型根本不知道会话工作区有什么文件。
- **修复**：适配器每轮把会话工作区清单（深度/数量封顶）注入 A1 提示；
  显式附件保持更强的"必须先执行"强令；纯问答不受影响。
- **修复后实测**（真实浏览器 + 真实任务）：同一任务从编造变为真实
  执行，qc_metrics.csv 落盘登记，25 个细胞指标与实际上传矩阵零不匹配。

浏览器级验收（全部通过，截图存档于会话产物）：注册→仪表盘→三场景
分析（PyDESeq2 DE 全 7 显著基因正确、KM 双曲线带置信区间、单细胞 QC
精确）→ 产物预览（火山图/柱状图/KM 曲线均正确渲染）→ 耐久性（备份
60MB、整栈重启后登录态/历史/产物存活）。

**部署新鲜度 P0**（`ebad6f9`）：fusion-api 服务镜像内 3 个月前的前端
构建且 index.html 无缓存策略——用户部署后被静默回退到旧产品且注册/
登录死循环。修复：dev compose 挂载新构建 dist + app shell
`Cache-Control: no-cache`。

门禁：`614 passed, 2 skipped, 1 deselected`。资源画像（14 GiB 机器，
全程无压力）：fusion-api ≤190 MiB、runtime ≤230 MiB、executor ≤470
MiB（会话命名空间累积导入科学栈）、r-base ≤85 MiB。

已知小缺陷（不阻塞）：登录后 URL 不同步（渲染仪表盘但停留在 /login）；
助手回答暴露内部绝对路径（商用前映射为用户可读产物名）。

portable 容器零接触。备份：`.runtime/backups/`（保留 7 日 + 4 周）。

## 2026-09-08 会话记录（工作区迁移闭环、浏览器级调试与优化方案）

针对工作区从外置盘 `/path/to/external-drive/` 迁移至本地 NVMe `/path/to/workspace/`
后的一系列状态进行端到端闭环排查、修复与验证：

1. **已知小缺陷闭环修复**：
   - 登录后 URL 不同步：`services/fusion_web/src/components/auth/AuthProvider.tsx`
     修改 `validateNext` 回退至 `/app`，浏览器端实测登录后地址栏无缝同步为 `/app/`。
   - 内部绝对路径泄露：`biomni/agent/runtime_adapter.py` 注入 `naming_note`，
     约束智能体在汇报产物时仅使用纯文件名（如 `de_results.csv`）。
2. **数据湖挂载缺陷修复（Errno 30 根因封堵）**：
   - **缺陷**：首次在 Web 输入框发送消息时报错 `[Errno 30] Read-only file system: '/app/data/biomni_data'`。
     根因为 `deploy/compose.dev.yml` 默认回退路径仍硬编码旧外置盘绝对路径，且容器未重建，
     导致 `/app/data` 挂载为空只读目录，A1 初始化检查目录时内核直接报错拦截。
   - **修复**：`deploy/compose.dev.yml` 默认路径升级为相对路径
     `${BIOMNI_DATA_PATH:-../../biomni-portable-deploy/app/data}`，`--force-recreate`
     拉起后完整 14GB 数据湖正确只读挂载，对话测试恢复正常流式响应。
3. **真实浏览器 DevTools 端到端调试**：
   - 通过 Chrome 9222 远程调试通道驱动真实浏览器，走完访问拦截 → 注册切换 →
     登录认证 → URL 同步 → 项目/会话加载 → 国际化切换全流程。
   - 13 个网络请求全部 200 OK，控制台零 JS 报错，4 张全高清状态截图归档（`debug_*.png`）。
4. **全套自动化测试回归**：
   - 后端离线门禁：`614 passed, 2 skipped, 1 deselected`（30 秒全绿）。
   - 前端检验：typecheck 通过、33 个单元测试全过、production build 编译成功。
   - 运行栈端到端烟测：`python3 scripts/smoke_dev_stack.py` 全部 **12/12 步通过，0 跳过**。
   - 领域任务真实计算评测：`python3 scripts/eval_domain.py --task group_stats` 
     **4/4 检查全过**（真实工具调用、真实 CSV 产物落盘、Ground Truth 数值完全精确）。
5. **系统性优化方案归档**：
   - 输出详尽规划文档 `docs/plans/ui-and-business-logic-optimization-plan.md`，
     涵盖空状态引导卡片、输入框 Sans 字体与高度自适应、产物预览 Tab 化收拢、
     大文件 Multipart 流式直写与 Executor 真实进程 Cancel 中断机制。
6. **状态面板历史错误残留缺陷修复**：
   - **缺陷**：后端挂载修复且新消息已成功回复后，前端右侧“当前状态”面板仍显示旧报错 `[Errno 30] Read-only file system: '/app/data/biomni_data'`。
   - **根因**：`CurrentStatus.tsx` 中的 `latestRun(runs)` 硬编码取 `runs[0]`，而 API 按时间正序返回 runs，`runs[0]` 是会话历史上最早的失败 run。后续即使多次成功，面板也永远被首个失败 run 污染。
   - **修复**：`latestRun` 改为按时间戳降序获取最新 run；`deriveAgentStatus` 提升实时流式判断优先级；新增 `CurrentStatus.test.ts` 6 项测试覆盖（测试用例增至 39 项）；重新编译 `dist/` 部署；真实浏览器刷新后验证状态面板已彻底转绿，正常显示“已完成 / 当前没有正在运行的任务。”。


