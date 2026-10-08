# Workflow Reliability Verification — 2026-10-08

## 范围

本轮只收紧现有 `Web → Fusion → A1 Runtime → Executor` 主链，没有引入新的编排框架、依赖平台或强制科研表单。主要变化：

- 真实结果视图不再以 benchmark 或合成值掩盖空数据、解析失败和表达数据缺失。
- 原始 P 值不再冒充 FDR；非法、缺失或越界统计值不进入专用图表。
- 预览截断在图表模式持续可见，图表不再暗示代表完整文件。
- `run_id` 贯穿 Fusion、runtime 和 executor；同一 session 同时只允许一个活动运行。
- 持久 Python namespace 移入 session 子进程；取消和硬超时终止进程树并明确报告 namespace 重置。
- 取消 ACK 明确区分 `accepted`、`terminated`、`namespace_reset`，未确认终止不解锁下一运行；断连后的待取消运行在下一次读取或提交时对账，不引入后台调度器。
- Worker readiness、adapter 创建/绑定、重复创建 session 均有竞态回归；容量淘汰与异常死亡不再静默丢失变量。
- 当前运行结果按 run + 内容 SHA-256 归档，缺文件不登记，重复公告去重，同名文件的新版本不覆盖旧下载。
- 输入校验仅使用注册文件，显式设计列缺失时失败；不能证明完整执行来源的统计摘要保持 `provisional`。
- 归档/治理完成之前不发送成功 `done`；收尾失败时 SSE、计划事件和持久化 run 一致报告失败。
- 执行记录保留代码、代码哈希、profile 和运行环境信息；任务上下文提示不等同于确认设计。
- README 更新为当前实现、手动启动方式和已知限制。

未启动开发栈，未调用真实模型，也未声称验证所有组学工作流。

## 验证结果

- Python 默认离线测试：**776 passed, 3 skipped, 1 deselected**（84.24 秒）。命令：`BIOMNI_FUSION_DB_PATH='' .venv/bin/python -m pytest`，避免模块导入连接真实开发数据库。
- 跳过项：Playwright 未安装（1 个模块），可选 Gradio 未安装（2 项）；默认 marker 排除了 1 项 live 测试。没有临时排除失败测试。
- Runtime / executor 实现定向测试：**78 passed**；独立架构复审扩大至 **110 passed**，结论 `CLEAR`。首次 worker 取消的 8 轮对抗复现中，后代逃逸 marker 为 **0/8**。
- 前端测试：**27 files / 162 tests passed**。
- 前端 `npm run typecheck`：通过。
- 前端 `npm run build`：通过；保留既有大于 500 kB 的 chunk 提示，不将性能拆包扩大为本轮任务。
- Ruff 0.16：本轮修改的 Python 文件全部通过，直接调用缓存工具，没有再执行 `uv run`；`compileall` 通过。
- `git diff --check`：通过；新增行凭据模式扫描候选 **0**（非全面安全审计）。
- 开发 Compose 容器列表为空，端口 **18002/9683/8001/8010/8011** 无监听，无项目 server/test 进程；4 个 Compose 服务的 restart policy 均为 **`no`**。未发现名称匹配的项目 systemd unit 或用户 cron 自动启动项。

服务未启动，因此上述证据不是当前网页、LAN 连通性、真实模型分析或容器镜像运行的验收结果。

## Git 与停止条件

- 工作分支：`fix/workflow-reliability-20261008`，没有远程推送。
- `649d15b` 保存继承的开发基线，`6d18d3f` 锁定本轮范围与门禁。
- `cceedd9` 收紧 Fusion 失败与并发状态，`8975410` 删除真实图表中的合成结果掩盖。
- `262d239` 单独修正 LangChain lock；`c74aced` 提交 runtime 执行边界；`1cd952b` 提交结果溯源与终态；`6a6ef09` 提交前端取消确认。
- 修改前数据库/工作区备份：`.runtime/backups/pre-reliability-20261008.tar.gz`，35,336,204 字节，权限 600；不包含模型凭据，不提交 Git。
- 本轮停止条件已满足：已选缺陷有回归覆盖、离线门禁通过、复审阻断关闭、修改分批提交。没有宣称项目已经不存在其他优化空间。

## 环境事故记录

一次误执行的 `uv run --frozen ruff ...` 在找不到 Ruff 前先同步了项目 `.venv`，将：

- `langchain-core` 降至 `1.4.0`
- `langchain-protocol` 降至 `0.0.15`

这与已存在的 `langchain-openai 1.6.1` 不兼容，导致导入缺少 `ModelAPIError`。随后仅对本地 `.venv` 做了局部恢复：

- `langchain-core 1.6.7`
- `langchain-protocol 0.0.19`

误同步前的精确包快照没有被采集，同步还涉及未完整记录的其他包，因此不能声称已经恢复到原始精确状态。已用只更新 lockfile 的解析将上述两个版本固化到 `uv.lock`（无环境同步），提交为 `262d239`；`uv lock --check --offline` 通过。当前 `uv pip check` 另报告 `httpx2` 要求 `idna>=3.18`、实际为 `3.14`；其来源未确认，不属于本轮可靠性修复范围，没有继续安装、升级或掩盖。

## 已知边界

- 非 RNA 模态的专属确定性门禁仍可能为 `NOT_RUN`，不能把通用执行能力宣传为已验证的全组学流程。
- 取消持久 Python worker 会丢失其内存变量；磁盘文件仍按运行归档和工作区规则处理。
- SQLite 尚无正式 schema migration 工具。
- 本轮证明了开发路径的行为，不构成生产级多租户隔离、安全沙箱、资源治理或商业许可证明。
- Live/模型测试需要外部凭据和运行中的开发栈，必须与默认离线测试结果分开报告。
