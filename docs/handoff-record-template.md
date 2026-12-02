# 交接/发布记录模板

每次交接或发布复制本模板填写一份，追加到 `docs/archive/PROJECT_HANDOFF.md`（或在
`docs/reports/` 存档）。只记录事实与位置，**不要粘贴密钥、密码、Cookie、
数据库内容或日志原文**。

```markdown
## YYYY-MM-DD 交接记录（简述）

- 核实基线：
  - 后端默认门禁（docker 命令）：`N passed, M skipped` 等原始输出摘要
  - 前端：typecheck / vitest / build 结果
  - 磁盘可用空间与明显增长点（.runtime/、Docker 日志/镜像）
- 本次变更提交：<短哈希 列表，每个一句话>
- 服务状态：`docker compose -f deploy/compose.dev.yml ps` 摘要；portable 基线
  服务状态摘要
- 健康检查：`GET /health` 原始输出
- live 烟测：`pytest -m live` 或 `scripts/smoke_dev_stack.py` 的结果
  （哪些步骤 SKIP 及原因）
- 备份：位置 + MANIFEST 的 commit/时间戳（不含凭据）
- portable 是否零接触：是/否（若否，逐条说明改了什么、为什么）
- 已知问题与降级：
- 下一步优先级（给下一个接手人）：
```
