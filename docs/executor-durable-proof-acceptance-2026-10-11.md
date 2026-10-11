# 执行器停止证明持久化验收 — 2026-10-11

基线 `9954422`，代码/测试修复 `805a385`。本轮只补执行器停止事实跨进程重启的恢复能力，
不增加调度器、自动重放、新依赖或组学规则；不启动 portable/legacy/生产。
先补失败回归，再修复，最后独立审查与隔离真实服务复测。

## 修复与契约

- 每个物理 Executor 使用独立私有 SQLite 日志和随机 incarnation。
  精确 run/target 在启动或远端派发前登记；内核独占锁阻止两个控制进程
  同时拥有日志。事务提交失败不返回停止成功。
- 显式取消要求所有登记目标均确认停止；优雅关闭只证明本实例的物理目标，
  不冒领远端责任。远端原始地址持久保存，修改配置不能遗忘旧目标。
- 持久 Python worker 使用新 nonce，不把复用的 session key 当成旧 worker。
  已确认物理终止后写盘失败，重试仅补写证明，不再次向可能复用的 PGID 发信号。
- 已确认取消和优雅关闭证明跨 API 重启保留；同一 ID 的同步、流式或会话
  重放均拒绝。未知 ID 没有证明，不创建成功收据。持久证明不按 256 条缓存淘汰。
- 取消回执要求精确 run ID（Runtime 同时校验 session ID）和真正的布尔值。
  字符串、数字、空值、身份不符及矛盾字段不能升级成停止事实，不能关闭活动流。
  部分 worker 已重置但其他目标未确认时，允许 `namespace_reset=true`、
  `terminated=false`，不把部分完成说成全部停止。
- 日志不可读时仍尝试停止内存中拥有的精确本地/会话/远端目标，再报告失败；
  不从当前 runner 配置猜测旧运行目的地。恢复原日志后可精确重试。

## 部署与权限边界

开发 Compose 配置 `BIOMNI_EXECUTOR_STATE_ROOT=/var/lib/biomni-executor/proofs`，
Python 与 R 各有独立持久 named volume；全部服务仍为 `restart: no`。
普通未配置该目录的宿主机执行模式仍只有内存证明，不宣称重启安全。
停止开发栈使用 `docker compose -f deploy/compose.dev.yml down`；
有待确认运行时不要加 `-v` 删除证明卷，也不要手工替换日志。

持久模式必须使用 root 控制进程、内核 `NoNewPrivs=1` 和工作区外的受保护路径；
目录 `0700`、数据库/锁 `0600`，不合格配置拒绝启动。提交的本地进程降到
UID/GID 1000、清空补充组；会话 worker 使用 spawn，避免继承控制面日志对象
和描述符，降权完成后才报告就绪。

仅调整选中工作目录和已有 `results/`、`.scratch/` 一级容器目录的所有权，
拒绝这些容器路径上的符号链接；不递归修改上传数据、历史结果或冻结文件。
为了保留工作区根目录输出能力，分析代码仍能重命名/删除根目录入口；
因此这不是原始输入防篡改或多租户隔离证明。

## 最终源码真实服务测试

现有本地 Python/R 镜像、独立临时网络/证明卷、localhost 19820/19821，
全新合成工作区；最终执行器源码测试标识 **`0d97f8bd`**，共 **14 个场景**。

| 场景 | 核验结果 |
|---|---|
| Python 本地/会话、Bash、真实转发 R | 无法改写私有日志/锁；有效结果可写 |
| 持久 Python namespace | 连续命令可复用变量；取消后诚实报告重置 |
| 同 run 本地与会话任务 | 所有受控目标停止后才确认 |
| 本地/会话显式停止后重载 | 回执保留，跨模式重放 409，无迟到标记 |
| 活动本地/会话及空闲 worker 优雅重载 | 物理目标清理后提交证明，无迟到标记 |
| API SIGKILL 负对照 | 遗留任务实际写出标记；新 API 保持未确认、拒绝重放 |
| Router 重载后停止远端 R | 仍请求原登记 runner，不冒充本地关闭已停止远端 |
| 旧 root-owned 输出容器中新任务 | mean=6、total=24；旧文件内容/所有权保持不变 |
| 真实日志 I/O 故障 | 首次 HTTP 500 但继续停止本地/远端；恢复原日志后重试成功 |

SIGKILL 对照的精确测试进程组由测试工具清理，这不是产品自动回收，
清理后产品仍不补造停止证明。检测到负对照标记，说明迟到文件检查确实有效。

原始证据在 `.runtime/executor-proof-20261011/evidence/`，包括
`receipt-red.txt`、`receipt-green.txt`、`0d97f8bd-live.json`、服务日志与
`shutdown-source-final.json`；日志、凭据、数据库和合成运行产物不入 Git。
离线重现：

```bash
.venv/bin/python -m pytest tests/test_executor_stop_proofs.py \
  tests/test_executor_durable_restart.py tests/test_cancel_receipt_validation.py -q
BIOMNI_FUSION_DB_PATH='' .venv/bin/python -m pytest -q
docker compose -f deploy/compose.dev.yml config --quiet
```

## 门禁与保留风险

- 最终源码 Python 全量 **1029 passed / 3 skipped / 1 live deselected**
  （112.24 秒）；跳过项为未安装 Playwright 和两个可选 Gradio 测试。
- 前端 **232 passed / 29 文件**；typecheck/build 通过。既有 localStorage、
  导航模拟和构建包体积警告保留，本轮未改前端业务功能。
- 改动 Python 文件的 Ruff、compileall、diff-check、Compose 配置和
  `eval_domain.py --selftest` 通过。全仓 Ruff 仍有 **147 项既有诊断**，
  与归档 HEAD 的路径、规则、位置和消息逐项相同；不宣称全仓 lint 全绿。
- 独立只读审查最终 **APPROVE**，17 个改动文件无未解决阻塞；审查者另跑
  **188 项针对性测试**通过。原生 LSP 不可用，未把它记作通过。
- 最终证据为 `python-source-final.txt`、`frontend-source-final.txt`、
  `source-final.sha256` 和其余 `*-source-final.*` 文件；不复用早期快照冒充最终结果。

领域评估器 selftest 只检验评估逻辑，不是新的科学、真实模型或浏览器业务验收。

SIGKILL 时未确认的执行仍可能留下孤儿任务；不根据 PID/注册表缺失推断停止，
也不自动接管旧进程组。进程组控制不覆盖主动 setsid 逃逸，完整容器终止是
更强边界。掉电/存储损坏、生产多租户、配额、安全沙箱与外部资产许可尚未证明。
下一片优先做最小 SQLite schema 版本管理，不继续堆 UI 或预写组学规则。

精确临时容器、卷和网络均已移除，11 个捕获 PID 消失；18002、9683、8001、
8010、8011、19820、19821 无监听。没有新增自启动，无关 beszel-agent 保留。
既有 AGENTS.md、CLAUDE.md 和冻结验收记录不变；仅本地 Git 提交，不推送。
