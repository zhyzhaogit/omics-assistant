# ToolUniverse 接入：可选 Executor helper

## 当前交付

组学助手通过 [Executor helper](../services/executor/app/tooluniverse.py) 提供可选的公开查询。
管理员配置 provider 后，Executor 才能执行查询。[独立 CLI 探针](../scripts/tooluniverse_mcp_probe.py)
用于单独验证协议。两者默认关闭。

选择依据：官方 [仓库](https://github.com/mims-harvard/ToolUniverse) 与
[文档](https://zitniklab.hms.harvard.edu/ToolUniverse/)。预检参考发行版 **1.5.7**，
源码检查快照 `29910718`；Apache-2.0 不代替各下游 API、数据的许可审查。

[运行时提示](../services/agent_runtime/app/native_agent/prompts.py)负责向模型说明可用能力。
Executor worker 在独立进程中导入 helper，运行时进程中注册的动态模块仅在该进程内可见。

## 窄接口与使用方式

`services.executor.app.tooluniverse.query_uniprot_function` 与
`scripts/tooluniverse_mcp_probe.py` 都固定调用
`UniProt_get_function_by_accession`，只接受一个规范的公开 UniProt accession。
不接受任意工具名、自由文本、URL、文件路径或矩阵；管理员启动命令不交给模型。
在 Executor 中，helper 的 `run_id` 自动绑定当前执行；传入不一致的值会被拒绝。

Executor 中仅有以下窄接口：

```python
from services.executor.app.tooluniverse import query_uniprot_function

result = query_uniprot_function("P05067")
```

管理员在 `deploy/compose.dev.yml` 中通过环境变量配置 provider 命令（JSON 数组），
例如 `BIOMNI_TOOLUNIVERSE_COMMAND='["/opt/tooluniverse/bin/tooluniverse-smcp-stdio","--categories","uniprot"]'`，
并可设置 `BIOMNI_TOOLUNIVERSE_TIMEOUT_SECONDS`。Runtime 的
`BIOMNI_TOOLUNIVERSE_ENABLED` 默认是 `false`；启用后仅向执行提示增加这项能力说明。
provider 进程由 helper 在当前 Executor worker 进程组内启动，现有 Executor worker 的
超时、取消和关闭流程负责回收它；MCP SDK 的独立 session 由 stdlib wrapper 绑定
parent-death signal，并在 provider 派生子进程时一起清理。

启用后，helper 尝试在当前工作区写入 `results/tooluniverse/<run_id>/<accession>.json`，
记录来源、查询参数、哈希、状态和时间。写入成功时返回 `evidence_artifact_path`，
失败时返回 `evidence_artifact_error`。核对归档时，按该次运行的 `run_id` 查找产物记录。

探针省略 `--server-command` 时返回 `status: disabled`。指定 provider 后，探针可访问公共 API。
不用 compact mode：它只暴露通用执行入口，不能充当工具授权白名单。
`--server-command` 必须最后给出，且必须是可信管理员配置。

探针使用临时 cwd/HOME 和固定最小 PATH，不继承模型密钥、代理或用户目录配置。
启动可执行文件必须使用绝对路径，provider stderr 丢弃，不缓存无界日志。
**这不是 OS 沙箱**：真实 provider 仍须置于无用户数据/凭据挂载的独立容器，
并限制网络出口；本地 stdio 进程仍具有启动用户的文件访问权限。

## 返回与证据边界

- JSON 包含查询参数及 SHA-256、受支持的文本内容块/结构化 JSON、响应 SHA-256、
  时间和协商的 MCP 协议版本。
- `provider_target` / `target_provider_release` 是接入目标；`server_reported` 是
  服务端自述，`record_url_hint` 只是该 accession 的参考链接，不证明实际数据来源。
  `provider_version_verified: false` 明示未验证安装版本，
  `result_semantics_verified: false` 明示未验证结果科学语义。
- 独立 CLI 的 `run_id` 由调用方提供，只用于关联探针结果。Executor helper 优先使用当前执行的 `BIOMNI_RUN_ID`。
- 缺依赖、缺工具、断线、MCP/JSON 错误、空响应、超时均不报成功；拒绝
  resource/image/audio。返回内容超过 64 KiB 时只保留哈希和大小，不截断成成功。
- 大小检查发生在 SDK 接收之后，不构成内存/网络限额。超时包含初始化、发现和
  调用；SDK 进程回收可能增加退出耗时。异步取消向上传播，不伪造 Fusion 停止回执。
- 外部内容是不可信参考资料，不是系统指令，也不证明科学结论正确。没有自动重试、
  缓存重放或把失败静默替换成本地/模型答案。

`protocol_ok` 仅代表 MCP 调用成功，不证明服务确实是 ToolUniverse 或响应科学有效。
CLI 的 `protocol_ok`/`disabled` 退出码为 0，外部失败为 1，参数错误为 2。

## 历史验收

当前离线检查见[探针与 Executor 测试](../tests/test_tooluniverse_probe.py)。以下记录对应 2026 年 10 月的验收环境。

主环境没有 MCP SDK，相应协议测试明确跳过。用现有
`local/biomni-runtime:stdlib-py31113-v1` 镜像中的 **MCP 客户端 1.12.3**，
在 `--network none --read-only`、临时 `/tmp`、仅只读源码挂载的自动移除容器中，
2026-10-17 通过 fake stdio server 执行真实协议测试，**59 项通过**，包括分页、多块返回、结构化 JSON、
错误、输出上限、环境隔离，以及超时/取消后 provider **及一个直接子进程均不再运行**。
这是离线协议证据，不是 ToolUniverse 1.5.7 或真实 API 兼容性证明。

真实公开查询验收见 [2026-10-15 记录](archive/tooluniverse-live-acceptance-2026-10-15.md)。

同日完整 Python 离线回归：**1168 passed / 24 skipped / 1 deselected**。
其中 21 个 MCP 跳过项已在上述镜像中执行，另 3 个为缺少 Playwright/Gradio；
Ruff、格式检查、改动文件 compileall、`git diff --check` 和领域评分器 selftest 通过。
未运行真实模型、浏览器或科学 API 业务验收；未改前端、主依赖、上游 `biomni/`、
生产/portable 配置或真实数据库；仅在开发 Compose 中加入默认关闭的配置项。
项目服务保持停止，重启策略仍为 `no`。

## 尚未完成

1. 补充用户可见的 provider 失败状态，并在真实运行流中复测取消回执。
2. 在隔离 provider 中复测真实模型选用工具；完成后再评估是否需要 UI 配置。
