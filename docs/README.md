# 组学助手（Omics Assistant）v3 文档索引

从[项目说明](../README.md)了解工作台，从[架构说明](../DETAILS.md)查看服务分工和发行范围。

## 架构与设计契约

- [核心事件契约](architecture/fusion-event-contracts.md) — 前后端控制面 SSE 事件与任务状态机权威定义
- [用户隔离威胁模型](security/user-isolation-threat-model.md) · [路由与资源权限矩阵](security/auth-route-resource-matrix.md)
- [产品 UI 设计规范](../DESIGN.md) — Web 工作台界面原则与交互约束
- [品牌与命名边界](product-rebrand-2026-10-19.md) — 组学助手（Omics Assistant）与上游 Biomni 的标识边界
- [开发部署说明](../deploy/README.md) — 本地开发栈（`deploy/compose.dev.yml`）、备份与领域评测说明
- [ToolUniverse 集成说明](tooluniverse-integration.md) — 可选外部公开查询工具边界
- [UAT 浏览器验收场景](uat-scenarios.md) — 端到端科研用户测试场景
- [交接记录模板](handoff-record-template.md) · [旧版 Shadow 栈运维说明](fusion-shadow-runbook.md)

## 运行时与技能

- 运行时入口位于 [`services/agent_runtime/app/main.py`](../services/agent_runtime/app/main.py)，由 [Native Agent](../services/agent_runtime/app/native_agent/) 处理工具调用。Compose 服务名沿用 `biomni-runtime`。
- [技能目录加载器](../services/skill_catalog.py)默认读取 [`omics_assistant/skills/library/`](../omics_assistant/skills/library/)，[清单](../omics_assistant/skills/library/catalog.json)记录内置文档的来源和版本。`BIOMNI_KNOW_HOW_DIR` 可覆盖默认目录。

## 上游声明与旧版资料

[NOTICE](../NOTICE) 和[许可说明](../license_info.md)记录上游 Biomni 的来源、修改和许可边界。
旧版 Python 包的 Sphinx 构建、配置、依赖冲突和 MCP 教程可在 Git 标签 `v2.1.1` 的 `docs/` 下查阅。

## 验收与工程记录（2026-10 ~ 2026-12）

- [22 项领域评测与 RDKit + ChEMBL/PubChem MCP 验证报告（2026-12-05）](benchmark-eval-2026-12-05.md) — 核心组学、防幻觉边界、自愈恢复与 AI 制药（RDKit/ChEMBL/PubChem）22 题 Eval Scorecard 与 Token/时延遥测
- [端到端烟测与 7 项领域评测报告（2026-12-02）](benchmark-eval-2026-12-02.md) — 独立构建栈 `smoke_dev_stack.py`（12/12）与初版 `eval_domain.py`（7/7）实测记录
- [核心用户流程增量验收](archive/core-journey-acceptance-2026-10-20.md)
- [科学设计与交付一致性验证](archive/scientific-design-followup-2026-10-20.md)
- [报告协议故障隔离与公式顺序诊断](archive/report-protocol-followup-2026-10-20.md)
- [真实公开数据（RNA-seq / 代谢组）验收](archive/real-data-acceptance-2026-10-09.md) · [公开数据验收脚本](../scripts/acceptance/README.md)
- [工作流加固验收](archive/workflow-hardening-acceptance-2026-10-20.md)
- [正确性修复验收](archive/correctness-repair-acceptance-2026-10-20.md)
- [运行级证据与归档验收](archive/run-evidence-acceptance-2026-10-11.md)
- [执行器生命周期与持久停止证明](archive/executor-durable-proof-acceptance-2026-10-11.md)
- [SQLite Schema 原子升级验收](archive/sqlite-schema-acceptance-2026-10-11.md)

## 历史调研与交接归档

- [项目交接历史记录](archive/PROJECT_HANDOFF.md)
- [BioMesh 架构蓝图](archive/Agentic_Bioinformatics_Research_OS_BioMesh_v2.0.md)
- [技术架构调研 v1](archive/Agentic_Bioinformatics_Research_OS_Technical_Architecture_v1.md)
- [生物分析智能体前沿方案调研（BioMesh）](archive/生物分析智能体前沿方案调研与未来架构设计（BioMesh）.md)
