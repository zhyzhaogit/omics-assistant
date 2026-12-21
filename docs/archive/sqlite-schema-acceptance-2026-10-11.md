# Fusion SQLite schema 版本管理验收 — 2026-10-11

基线 `8a409e4`，代码与测试提交 `56fb7ef`。本轮仅建立最小数据库版本与原子升级边界，不引入 ORM、
Alembic、调度器、新依赖或新的分析流程；未启动开发/portable/legacy/生产服务。
真实用户数据库和冻结结果未参与迁移测试。

## 缺陷与修复

原 `_init_db` 每次打开数据库都建表、探测列、回填 owner、去重产物并刷新默认用户。
两处 `sqlite3.executescript` 会提交已有事务；后续失败不能回滚此前的 DDL，
可能留下半套升级状态。先跑现有 25 项存储基线，再补 18 项 RED 验证该缺口。

- 使用 SQLite 原生 `PRAGMA user_version`，当前 `FUSION_SCHEMA_VERSION=1`。
  新库及已知未版本化 Fusion 库执行一次 v0→v1；v1 不重复清理或回填。
- `BEGIN IMMEDIATE` 在读取版本之前取得升级锁。已有 DDL 改为固定 SQL 元组，
  逐条 `execute`；建表、ALTER、去重、owner 回填、seed 和版本更新同一事务，
  最后提交。失败回滚，磁盘和 `:memory:` 都适用；无运行时 SQL 解析器。
- 空 v0 可初始化；非空 v0 和所有 v1 都要求真正的 `sessions` 表，包含
  `id`、`workspace_path`、`created_at`、`updated_at`。签名不符、同名 view、
  空 v1、负数或未来版本，在任何结构/数据/版本修改前拒绝。
- 保留原来经过回归验证的升级规则：缺失 owner 分配给既有 disabled 本地用户，
  重复产物路径保留日期/ID 排序的最新元数据。只去重数据库记录，不删除结果文件。
  原 legacy 重复测试明确设置 version0，不再把破坏 v1 schema 当成正常旧库。
- 不改科学记录字段、运行状态、事件分配或分析脚本；`save_claim` 的旧列分支
  本轮保留，没有借迁移重建科研记录。

## 测试与业务回归

全部测试使用临时合成数据库。新增 schema 测试最终包含 **20 个实例**，
其中真实启动四个独立进程并发打开同一旧库，以及两个独立进程崩溃控制。

| 场景 | 核验 |
|---|---|
| 新磁盘/内存数据库 | version1，事务提交，`integrity_check=ok` |
| 已知旧布局升级 | 标题/时间/输入保持，owner/sha256 回填，最新产物元数据保留 |
| 当前 v1 再打开 | 不执行旧升级；数据库文件字节和默认用户时间不变 |
| 外部/签名错误/未来版本数据库 | 明确拒绝；整个文件字节不变，无种子或标记污染 |
| 新库/旧库/内存注入失败 | schema、数据、版本回滚；修复故障后可重试 |
| 四个独立进程并发升级 | 串行完成一次升级，均读到 version1，原记录保持 |
| 完成 DDL/数据后 SIGKILL | 未提交结构和数据回滚到原 v0，可再升级 |
| 写入未提交 version1 后 SIGKILL | 不泄漏成功标记，恢复仍为 v0，可再升级 |

同时覆盖原有会话、消息、文件、产物、认证 owner、科研契约持久化，及重启后的
未确认运行占用。针对性 **53 项通过**（2.97 秒），文档命令再次复跑
**53 项通过**（3.29 秒）。这不是新的真实模型、浏览器
或组学科学验收；模型、提示词和执行器未修改，不重复计算已有冻结结果。

## 使用与后续 schema 修改

普通启动自动执行受支持升级，不增加运维服务。部署到真实数据库前先停止写入、
做好 SQLite 完整备份；本轮没有实际升级用户库。不要通过手改 `user_version`
绕过失败，更不能让旧程序强行打开未来版本。

后续结构变更应新增明确的顺序升级步骤，并扩展版本门禁和旧库/回滚测试；
不能只修改版本常量或重写已经发布的 v1 升级。此处不预写空的 v2 或迁移注册框架。
签名检查只是最小身份边界，不是完整 schema 指纹、数据库修复或防篡改证明。

```bash
BIOMNI_FUSION_DB_PATH='' .venv/bin/python -m pytest \
  tests/test_fusion_schema_version.py tests/test_fusion_api_sqlite_persistence.py \
  tests/test_fusion_api_auth_storage.py tests/test_governance_storage.py \
  tests/test_fusion_restart_recovery.py -q
BIOMNI_FUSION_DB_PATH='' .venv/bin/python -m pytest -q
```

## 最终门禁与边界

- 最终源码全量 Python **1049 passed / 3 skipped / 1 live deselected**
  （125.52 秒）；跳过项为未安装 Playwright 和两个可选 Gradio 测试。
- 前端 **232 passed / 29 文件**，typecheck/build 通过；既有测试环境模拟和
  包体积警告保留。前端业务代码未修改。
- 修改文件 Ruff、compileall、diff-check、Compose 配置通过。全仓 Ruff
  **147 项既有诊断**与归档 HEAD 逐项一致，不声称全仓 lint 全绿。
- Python 静态证据使用 Ruff/compileall；独立复核的 Ruff LSP 对三个修改的
  Python 文件返回 0 diagnostics。领域 selftest 本轮未重跑，不将 schema
  回归冒充新的科学验收。
- 独立只读复核结论 **APPROVE**，未解决问题 0；确认 fresh schema 的字段/
  索引保持一致，事务原子性、拒绝错误数据库及验收命令复现结果符合计划。

原始证据位于 `.runtime/schema-version-20261011/evidence/`，包括
`signature-red.txt`、`targeted-final-run.txt`、`documented-command.txt`、`python-final.txt`、
`ruff-comparison.json`、`source-final.sha256`；运行数据、日志与数据库不入 Git。

实际本地数据库文件仅做只读哈希核对，两份文件内容保持不变；AGENTS.md、
未跟踪 CLAUDE.md、旧验收记录与原始/冻结资产保持不变。本地提交，不推送。
项目服务保持停止，未新增自启动。生产多租户、数据湖许可和更广的科学能力
仍未完成；schema 升级通过不代表整个产品已成熟。
