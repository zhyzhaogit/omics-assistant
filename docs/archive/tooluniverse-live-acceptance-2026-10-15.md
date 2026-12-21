# ToolUniverse 真实公开查询验收（2026-10-15）

> 历史记录：本文记录当日独立探针验收时尚未完成的边界。后续已增加默认关闭的
> Executor 固定 helper 与 run-scoped provenance 产物，当前状态以
> [`tooluniverse-integration.md`](tooluniverse-integration.md) 为准；以下“没有证明”
> 仍只描述当日测试范围，不是当前代码状态声明。

## 范围

这是一次独立、人工启动的 ToolUniverse 1.5.7 探针验收，不启动
biomni-next 服务，不挂载 `.runtime`、上传文件、数据湖、`.env` 或用户工作区。
ToolUniverse 安装在临时 `/tmp/tooluniverse-live.Edk45u` 虚拟环境中，未写入项目
`.venv`、`pyproject.toml` 或 `uv.lock`。临时环境结束后不属于项目运行时依赖。

安装命令：

```bash
uv venv /tmp/tooluniverse-live-XXXXXX --python 3.11
uv pip install --python /tmp/tooluniverse-live-XXXXXX/bin/python \
  --index-url https://pypi.org/simple 'tooluniverse==1.5.7'
```

## 实际版本与身份边界

| 项目 | 观察值 |
| --- | --- |
| ToolUniverse | `1.5.7` |
| MCP client | `1.30.0` |
| FastMCP | `3.4.8` |
| MCP `serverInfo.version` | `3.4.8` |
| ToolUniverse METADATA SHA-256 | `fef1098d6777c79ed12741623db18e5940de0e2389ce95a3ddb4c411cc62a5d3` |
| 完整临时环境 `pip freeze` SHA-256 | `0698ca2c11c481545d662bb42eddf9669beb06f913ca6948d65f0964e035dfdc` |

握手中的 `serverInfo.version=3.4.8` 是 FastMCP 服务端自报版本，不能当作
ToolUniverse 版本证明；探针因此保留 `provider_version_verified=false`。

## 正向查询

启动参数只加载一个工具，不启用搜索：

```text
/tmp/.../tooluniverse-smcp-stdio
  --include-tools UniProt_get_function_by_accession
  --no-search --max-workers 1
```

输入：`P05067`（公开 UniProt accession）。

观察结果：

- `status=protocol_ok`，不是 `verified_result`；
- 返回 5 段 UniProt 功能注释文本；
- 响应大小：2686 bytes；
- 响应 SHA-256：`8fc433124079b8581ffe91fd2f49d81a94493d538b7cde1ad84534e6090f2dd7`；
- MCP 协议版本：`2025-11-25`。

使用同一 accession 直接访问 `https://rest.uniprot.org/uniprotkb/P05067.json`，
得到 5 段 `FUNCTION` 注释；5 段文本前缀均可在探针响应中找到。这只是来源内容
的一致性抽查，不是统计或科学结论验证。

## 负向查询

输入：`Q00000`（不存在的公开格式 accession）。

- 直接 UniProt API：HTTP 404；
- ToolUniverse：`status=tool_error`；
- 响应包含 `UniProt API returned status code: 404`，未被伪装成成功；
- 响应 SHA-256：`2a4042d9497453b44b15a123a28fc204e2e6fa50b14073be3c2cb724ab730340`。

## 结论和限制

本次证明了：固定版本的 ToolUniverse stdio provider 可以在探针中启动；固定的
UniProt 工具能返回公开数据；上游 404 能穿透为明确失败；探针参数/响应哈希可记录。

本次没有证明：

- ToolUniverse 已接入 Fusion/A1 或 Executor；
- 模型能够自行选择或调用该工具；
- `run_id` 已写入 RunRecord，或取消回执已覆盖 provider；
- 真实多组学数据、统计结论或用户上传文件可以安全交给该 provider；
- 其他 ToolUniverse 工具、搜索、缓存、组合执行或第三方 API 已审核。

下一步仍应先做 Executor 的单一管理员配置窄接口，再补 run-scoped 证据和取消验收；
在此之前不加入主依赖、不启动 provider、不开放 UI 开关。
