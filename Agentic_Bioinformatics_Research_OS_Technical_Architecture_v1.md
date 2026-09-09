**Agentic Bioinformatics Research OS**

**Technical Architecture v1 + MVP Implementation Plan**

面向生物信息分析与科研推理的可执行智能体系统设计文档  
版本：v1.0｜日期：2026-09-08

# 0. 一句话开始提示词

**推荐直接给 Codex / Claude Code / Cursor 的启动提示词：**

You are a senior AI systems architect and full-stack engineer. Build an MVP of an Agentic Bioinformatics Research OS, not a chatbot. Use Next.js + TypeScript for the frontend, FastAPI + Pydantic for the backend, LangGraph for stateful agent orchestration with durable checkpoints and human-in-the-loop review, PostgreSQL for Research State / Decision / Artifact / Evidence records, LiteLLM as the model gateway, and Docker as the execution backend. The first MVP must support one auditable bulk RNA-seq workflow from counts.csv + metadata.csv to Research Brief, Scientific Plan, human checkpoint, edgeR/DESeq2 execution, artifact registration, validation, interpretation, and evidence-backed claims. Prioritize Research State, Adaptive Checkpoints, Artifact Provenance, Capability Registry, and Validator. Do not build a generic chatbot, do not add unnecessary microservices, do not add Kubernetes/Neo4j/MCP before the vertical slice works. Implement small modules with tests and keep every scientific decision traceable.

这句提示词可以作为第一轮开发指令。后续每次开发时，不要让 AI 自由发挥，而是围绕本文件中的模块、Schema、目录结构和开发顺序逐步推进。

# 1. 项目定位与总判断

目标不是做一个“会调用生信软件的聊天机器人”，也不是简单复制 Biomni，而是设计一个能够理解科研问题、主动搜索证据、规划分析、执行计算、验证结果、暴露不确定性，并允许研究人员在关键科学决策点介入的 Agentic Bioinformatics Research OS。

系统的核心资产不是模型本身，而是 Research State、Capability Registry、Artifact/Provenance、Decision History、Evidence Table、Validation Rules 与 Benchmark。模型可以换，科研状态和可追溯体系不能乱。

第一版应先跑通一个最小但完整的纵向链路：Research Question → Research Brief → Scientific Plan → Human Review → Capability Mapping → Docker Execution → Artifact Registration → Validation → Interpretation → Evidence-backed Claims。

| **维度**   | **错误方向**              | **推荐方向**                                       |
|------------|---------------------------|----------------------------------------------------|
| 产品定位   | Bioinformatics chatbot    | Agentic Research OS                                |
| 任务方式   | 一次性长链自主运行        | 阶段性、可暂停、可回滚、可分叉                     |
| 方法选择   | 固定流程模板              | 证据驱动 + 约束驱动 + Capability Registry          |
| 工具管理   | 把所有工具说明塞进 Prompt | Operation / DataType / Tool / Validator 结构化注册 |
| 结果可信度 | 跑完即默认可信            | Computational + Statistical + Biological Validator |
| 界面       | 纯聊天框                  | Research Workspace + Research Graph + Review Panel |

# 2. 对用户四个核心想法的谨慎判断

| **用户想法**                      | **判断**                                                             | **落地形式**                                                             |
|-----------------------------------|----------------------------------------------------------------------|--------------------------------------------------------------------------|
| AI 应根据顶级文献动态调整方法     | 合理，但不能盲目追新。最新论文不能直接覆盖统计学硬约束和方法学共识。 | Evidence-driven Planning + Evidence Hierarchy + Research Brief           |
| AI 需要分阶段出结果并允许人工纠偏 | 非常合理，是解决 Biomni 类长链走偏的关键。                           | Adaptive Checkpoints：固定阶段 + 风险触发 + 不确定性触发                 |
| 资源调度需要更好方案              | 合理，但资源不是单指 CPU/GPU。                                       | Model Router + Compute Router + Environment Resolver + Resource Contract |
| 前端和交互要重新设计              | 非常关键。科研 Agent 不能是 ChatGPT clone。                          | Research Workspace / Research Graph / Review Panel / Artifact Detail     |

# 3. 可公开的设计推理过程

以下是本方案的设计推理路径，用于记录为什么最后收敛到当前架构。

1\. Biomni 证明了“LLM reasoning + retrieval-augmented planning + code-based execution + biomedical tools/databases”的大方向可行，但长链自主运行仍可能因为中间一步走偏而导致最终结果不可靠。

2\. BioManus / BioinfoMCP 类 graph-native 思路提示：工具规模扩大后，不能再依赖“把所有工具描述放入 prompt 让模型选择”，而应把工具组织成 Data Type → Operation → Tool → Environment → Validator 的结构化 Capability Graph。

3\. 真实生物信息分析的错误常常不是代码报错，而是实验设计、统计单位、样本重复、批次校正、参考基因组、注释版本、方法适用性和结论外推的问题。因此必须有 Critic / Validator，而不是只检查 exit code。

4\. 科研工作不是线性问答，而是“假设—证据—分析—验证—修正—新假设”的循环。因此系统应以 Research State 和 Artifact 为中心，而不是以 chat message 为中心。

5\. Human-in-the-loop 不能做成每一步都审批，否则会造成 approval fatigue。更合理的是固定阶段 checkpoint 加风险/不确定性触发的 adaptive checkpoint。

6\. 你当前的 Win11 + Linux 双机条件足以实现 MVP。Win11 做 IDE/浏览器/交互端，Linux 做 Agent Runtime、数据库、Docker、生信执行和数据存储。

7\. 第一版不应上 Kubernetes、Neo4j、大规模 MCP 或复杂微服务；先用 PostgreSQL + 文件系统 + Docker + LangGraph 跑通可审计纵向链路。

# 4. 参考系统与吸收点

| **系统/方向**                   | **可吸收点**                                                            | **不宜照搬点**                                                    |
|---------------------------------|-------------------------------------------------------------------------|-------------------------------------------------------------------|
| Biomni                          | General biomedical AI agent；工具/数据库/软件整合；动态规划；代码执行。 | 不要只做“更多工具 + 更强 LLM”；需要更强的状态、验证、checkpoint。 |
| BioManus / BioinfoMCP           | Capability Graph、MCP-native、typed operations、可扩展工具生态。        | 第一版不要直接追求 1000+ tools 或完整 MCP 生态。                  |
| FlowAgent                       | 面向实际 workflow、HPC、Nextflow/Snakemake、日志、状态、验证。          | 不要一开始把所有 workflow engine 都接入。                         |
| BRAD / SRAgent                  | 文献、数据库、SRA 数据发现与分析组合。                                  | 不要让检索结果直接代替方法判断。                                  |
| AI Scientist / Agent Laboratory | 科研闭环、Human-in-the-loop、阶段性研究任务。                           | 第一版不要追求全自动论文生成或完全自主科研。                      |
| 国内 BioFord / 衍因等方向       | 科研工作台、实验/分析/知识系统闭环、企业级研发平台思路。                | 如果只做 UI 或平台包装，没有验证和可追溯，壁垒不足。              |

# 5. 总体系统架构

Win11 Development / Interaction Client  
- VS Code / Browser / DBeaver / Codex / Claude Code  
\|  
\| SSH / HTTP / WebSocket  
v  
Linux Agent Server  
- FastAPI API  
- LangGraph Orchestrator  
- PostgreSQL  
- LiteLLM Proxy  
- Docker Runner  
- Project Storage  
\|  
v  
Agents  
- Orchestrator  
- Scientist Agent  
- Evidence Agent  
- Execution Agent  
- Critic / Validator Agent  
\|  
v  
Research Objects  
- Research State  
- Research Brief  
- Scientific Plan  
- Capability Registry  
- Decision Log  
- Artifact / Provenance  
- Evidence Table  
- Scientific Claims

# 6. 核心模块定义

## Orchestrator

维护 Research State，控制 LangGraph 流程、checkpoint、恢复、分叉和状态更新。它不是负责全部推理的超级 Agent，而是状态机和协调器。

## Scientist Agent

负责科研问题理解、假设生成、实验设计判断、统计单位判断、分析层级确定和科学计划生成。

## Evidence Agent

负责文献和数据库检索、证据分级、方法学争议识别、Research Brief 生成。不是普通 RAG，而是 evidence research workflow。

## Execution Agent

把已批准的 Scientific Plan 映射到 Capability，生成 JobSpec，并通过受控 Docker Runner 执行。不得直接执行任意 LLM 生成的 host shell。

## Critic / Validator Agent

负责挑战当前分析，检查计算、统计、生物学三类错误，并在风险或不确定时触发人工审核。

## Capability Registry

记录 operation、input/output datatype、工具、环境、资源需求、适用条件、禁用条件和 validation rules。第一版用 YAML + PostgreSQL，不急用 Neo4j。

## Artifact System

所有数据、表、图、日志、脚本、报告都注册为 Artifact，并记录 derived_from、software、version、parameters、environment、job_id 和 validation。

## Research Workspace UI

前端不是纯聊天，而是 Project Overview、Research Graph、Review Panel、Artifact Detail 与 AI Dialogue 的组合。

# 7. 核心 Schema 草案

## 7.1 ResearchState

class Dataset(BaseModel):  
id: str  
path: str  
assay: str  
organism: str \| None = None  
role: Literal\["discovery", "validation", "reference"\] = "discovery"  
  
class Hypothesis(BaseModel):  
id: str  
statement: str  
status: Literal\["proposed", "active", "supported", "rejected", "uncertain"\]  
  
class Decision(BaseModel):  
id: str  
question: str  
choice: str \| None = None  
alternatives: list\[str\] = \[\]  
rationale: str \| None = None  
evidence_ids: list\[str\] = \[\]  
status: Literal\["pending", "approved", "rejected"\]  
  
class ResearchState(BaseModel):  
project_id: str  
research_question: str  
datasets: list\[Dataset\] = \[\]  
hypotheses: list\[Hypothesis\] = \[\]  
current_stage: str = "intake"  
decisions: list\[Decision\] = \[\]  
open_questions: list\[str\] = \[\]  
risks: list\[str\] = \[\]  
artifact_ids: list\[str\] = \[\]

## 7.2 Evidence

class Evidence(BaseModel):  
id: str  
source_type: str  
title: str  
doi: str \| None = None  
pmid: str \| None = None  
year: int \| None = None  
evidence_type: Literal\[  
"guideline", "benchmark", "method", "application", "review", "preprint"  
\]  
claim: str  
supports: str  
limitations: list\[str\] = \[\]  
confidence: float

## 7.3 JobSpec

class JobSpec(BaseModel):  
capability_id: str  
image: str  
command: list\[str\]  
inputs: list\[str\]  
outputs: list\[str\]  
cpu: int  
memory_gb: int  
network: bool = False  
working_dir: str  
timeout_minutes: int \| None = None

## 7.4 Artifact

class Artifact(BaseModel):  
artifact_id: str  
type: str  
path: str  
derived_from: list\[str\] = \[\]  
operation: str \| None = None  
software: str \| None = None  
software_version: str \| None = None  
parameters: dict = {}  
environment: dict = {}  
job_id: str \| None = None  
validation_status: Literal\["PASS", "WARN", "FAIL", "PENDING"\] = "PENDING"

# 8. LangGraph 工作流设计

START  
-\> understand_question  
-\> inspect_data  
-\> evidence_research  
-\> build_research_brief  
-\> review_research_brief \# interrupt  
-\> build_scientific_plan  
-\> review_scientific_plan \# interrupt  
-\> map_capabilities  
-\> build_execution_plan  
-\> execute_jobs  
-\> validate_artifacts  
-\> if FAIL: diagnose_and_replan  
-\> if UNCERTAIN: human_review  
-\> interpret_results  
-\> critic_review  
-\> if UNCERTAIN: human_review  
-\> final_claims  
END

第一版只要能做到 “plan → interrupt → approve → continue” 就已经具备核心形态。后续再加入 rollback、fork、alternative branch。

# 9. Human-in-the-loop 机制

| **Checkpoint 类型**              | **触发条件**                                                           | **用户动作**                                  |
|----------------------------------|------------------------------------------------------------------------|-----------------------------------------------|
| Stage Checkpoint                 | Research Brief、Scientific Plan、Major Interpretation、Final Claims    | Approve / Modify / Ask Why / Challenge / Fork |
| Risk-triggered Checkpoint        | 无生物学重复、设计矩阵不满秩、分组混淆、参考基因组不明、样本异常剔除等 | 选择保守分析、补充信息、修改设计、停止分析    |
| Uncertainty-triggered Checkpoint | 方法选择置信度低、文献矛盾、Critic 与 Planner 不一致                   | 比较方案、选择路线、要求敏感性分析            |

不建议每一步都审批。审批应集中在影响科学结论的节点，否则会产生审批疲劳，最后用户会机械点击。

# 10. Capability Registry 第一版格式

id: differential_expression.bulk.edger  
operation: differential_expression  
domain: bulk_rna_seq  
input_types:  
- count_matrix  
- sample_metadata  
requirements:  
biological_replicates:  
min_per_group: 2  
assumptions:  
- raw_integer_counts  
- independent_samples  
invalid_when:  
- no_biological_replication  
tool:  
name: edgeR  
environment:  
container: bioagent/edger:latest  
resource:  
cpu: 4  
memory_gb: 8  
outputs:  
- deg_table  
validation:  
- design_matrix_full_rank  
- sample_group_match  
- library_size_nonzero  
- fdr_present

# 11. Validator 设计

| **Validator**           | **检查对象**                                 | **示例**                                                   |
|-------------------------|----------------------------------------------|------------------------------------------------------------|
| Computational Validator | 命令、文件、格式、日志、退出码、版本         | 输出文件是否存在、CSV 是否可读、软件版本是否记录           |
| Statistical Validator   | 样本、重复、设计矩阵、模型假设、多重检验     | n=1/group 禁止可靠 DE；design matrix rank 检查；FDR 列检查 |
| Biological Validator    | marker、细胞注释、通路解释、已知生物学一致性 | T cell marker 是否支持 T cell 注释；结论是否超过证据强度   |

# 12. 资源调度设计

资源调度分三层：模型资源、计算资源、科学资源。

| **层次**             | **职责**                                                                  | **MVP 做法**                               |
|----------------------|---------------------------------------------------------------------------|--------------------------------------------|
| Model Router         | 为不同任务选择不同模型，并支持 fallback、cost tracking、provider 统一接口 | LiteLLM Proxy                              |
| Compute Router       | 决定任务在本机 Docker、Linux、HPC、Cloud 哪里跑                           | v0.1 只支持 Linux Docker                   |
| Environment Resolver | 锁定软件、容器、参考基因组、注释版本和命令参数                            | 优先 Docker/BioContainers，必要时 Bioconda |

Resource Contract example:  
  
task: bulk_rna_differential_expression  
cpu:  
min: 4  
preferred: 8  
memory:  
min: 8GB  
preferred: 16GB  
gpu:  
required: false  
storage:  
estimated: 5GB  
environment:  
container_required: true  
checkpoint:  
before_execution: true  
after_validation: true

# 13. 当前开发软件选择

| **用途**      | **推荐软件**                      | **说明**                                                   |
|---------------|-----------------------------------|------------------------------------------------------------|
| 主 IDE        | VS Code                           | 唯一主 IDE，避免 VS Code/Cursor/PyCharm 混乱。             |
| 远程开发      | VS Code Remote - SSH              | Windows 界面，Linux 环境运行。                             |
| AI 编程       | Codex + Claude Code               | Codex 做多文件实现/测试，Claude Code 做架构审查/复杂问题。 |
| 版本管理      | Git + GitHub                      | 从第一天开始 commit，AI 改代码前后必须 diff。              |
| 后端          | FastAPI + Pydantic                | API 与 Schema 强约束。                                     |
| Agent Runtime | LangGraph                         | 状态机、checkpoint、interrupt、resume、fork。              |
| 前端          | Next.js + TypeScript + React Flow | Research Workspace 与 Research Graph。                     |
| 数据库        | PostgreSQL + pgvector             | 第一版足够，不急单独向量库。                               |
| 模型网关      | LiteLLM Proxy                     | 统一多模型 API、routing、fallback、cost。                  |
| 执行环境      | Docker + Docker Compose           | 生信执行隔离，避免污染宿主。                               |
| 数据库 GUI    | DBeaver                           | 查看 projects/runs/artifacts/decisions/evidence。          |
| API 调试      | FastAPI docs，后续 Bruno          | 早期 /docs 足够。                                          |

# 14. Win11 + Linux 双机落地部署

Win11  
- VS Code  
- Windows Terminal  
- Git  
- Codex / Claude Code  
- DBeaver  
- Browser  
\|  
\| SSH / HTTP  
v  
Linux  
- Ubuntu/Debian  
- Git  
- Docker / Docker Compose  
- uv  
- Python  
- Node.js / pnpm  
- R  
- bioagent/  
- project-data/  
\|  
v  
Docker Compose  
- postgres  
- litellm  
- api  
- web  
- runner

# 15. 推荐代码目录结构

bioagent/  
├── apps/  
│ ├── api/  
│ │ ├── main.py  
│ │ ├── routers/  
│ │ ├── services/  
│ │ └── websocket/  
│ └── web/  
│ ├── app/  
│ ├── components/  
│ └── research-graph/  
├── agent/  
│ ├── orchestrator/  
│ ├── scientist/  
│ ├── evidence/  
│ ├── critic/  
│ └── execution/  
├── capabilities/  
│ ├── bulk_rna/  
│ └── common/  
├── runner/  
│ ├── docker_runner.py  
│ ├── job_manager.py  
│ ├── resource_manager.py  
│ └── validator.py  
├── models/  
│ ├── research_state.py  
│ ├── artifact.py  
│ ├── evidence.py  
│ ├── decision.py  
│ └── job.py  
├── migrations/  
├── tests/  
├── projects/  
├── docker-compose.yml  
├── pyproject.toml  
└── .env

# 16. MVP 范围

MVP 只做一个真正闭环，不追求通用万能。建议第一版只支持 bulk RNA-seq count matrix + metadata。

| **输入**                                      | **流程**                                                                                                        | **输出**                                                            |
|-----------------------------------------------|-----------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------|
| counts.csv + metadata.csv + research question | 数据检查 → Research Brief → Scientific Plan → Human Review → edgeR/DESeq2 → Validator → Interpretation → Critic | DEG table、QC、图表、解释、Evidence-backed Claims、Artifact lineage |

1\. 用户创建项目并输入科研问题。

2\. 上传 counts.csv 和 metadata.csv。

3\. 系统检查样本数、分组、重复、count 是否为整数、metadata 是否匹配。

4\. Evidence Agent 搜索方法学证据并生成 Research Brief。

5\. Scientist Agent 生成 Scientific Plan。

6\. Human Review 页面显示推荐方法、理由、证据、风险、替代方案。

7\. 用户 Approve 后，Execution Agent 生成 JobSpec。

8\. Docker Runner 执行 edgeR/DESeq2。

9\. Artifact System 注册 DEG 表、日志、脚本、参数和输出。

10\. Validator 检查统计和文件结果。

11\. Critic Agent 检查解释是否过度外推。

12\. 系统输出可追溯结论，并允许用户 Challenge / Fork / Rollback。

# 17. 前端交互设计

| **页面**         | **核心内容**                                                                  |
|------------------|-------------------------------------------------------------------------------|
| Project Overview | Research Question、Dataset、Hypothesis、Current Stage、Risk、Recent Decisions |
| Research Graph   | 数据、QC、计划、执行、验证、解释等节点的 DAG / Research Tree                  |
| Review Panel     | 推荐决策、理由、证据、风险、替代方案、Approve/Modify/Challenge/Fork           |
| Artifact Detail  | 结果、代码、参数、环境、日志、验证、父级 artifact                             |
| Dialogue Panel   | 只作为辅助交互入口，不作为主界面。                                            |

Research Node example:  
  
Pseudobulk Differential Expression  
Status: Completed  
Method: edgeR QL  
Why: biological samples are the statistical units  
Input: count matrix + metadata  
Output: DEG table  
Validation: PASS  
Actions: View Results / View Code / View Logs / View Evidence / Challenge / Rollback / Fork

# 18. 实际开发顺序

1\. 在 Linux 上建立 bioagent 仓库，并初始化 Git。

2\. 用 Docker Compose 启动 PostgreSQL 和 LiteLLM。

3\. 用 uv 初始化 FastAPI 后端。

4\. 定义 ResearchState、Decision、Evidence、Artifact、JobSpec 五个核心 Pydantic model。

5\. 建立 PostgreSQL 表和 Alembic migration。

6\. 用 LangGraph 实现 question → brief → interrupt → approve → continue 的最小工作流。

7\. 实现 FastAPI endpoint：create project、start run、get run state、resume checkpoint。

8\. 实现一个 Capability：bulk RNA-seq metadata/counts inspection。

9\. 实现一个 Docker Runner，但只允许执行结构化 JobSpec，禁止任意 shell。

10\. 加入 edgeR 或 DESeq2 capability，跑通 count matrix 的差异分析。

11\. 实现 Artifact 注册和 provenance 追踪。

12\. 加入 Validator，先实现 metadata、replicate、design matrix、output file 检查。

13\. 做 Next.js 前端：Project、Research Graph、Review、Artifact 四个页面。

14\. 加入 Evidence Agent 的第一版，先用 PubMed / Semantic Scholar / Crossref 等检索方法学证据。

15\. 加入 Critic Agent，测试它能否发现无重复、分组混淆、方法不适配等问题。

16\. 做第一套 benchmark：正确数据、错误 metadata、n=1、错 genome、缺文件、坏 count matrix。

17\. bulk RNA-seq 闭环稳定后，再扩 scRNA-seq pseudobulk。

18\. 核心闭环稳定后，再考虑 MCP、Nextflow、HPC、Neo4j、MinIO、Kubernetes。

# 19. 分阶段开发提示词模板

## 19.1 初始化项目提示词

Create the initial repository structure for bioagent. Use FastAPI, Pydantic, LangGraph, PostgreSQL, Alembic, Docker Compose, and Next.js. Do not implement unnecessary features. Create models for ResearchState, Decision, Evidence, Artifact, and JobSpec. Add tests for model validation. Keep modules small and typed.

## 19.2 LangGraph 工作流提示词

Implement a minimal LangGraph workflow: understand_question -\> build_research_brief -\> human_review_interrupt -\> build_scientific_plan -\> human_review_interrupt -\> end. Persist state. Add FastAPI endpoints to start a run, fetch current state, and resume a paused checkpoint with approve/modify/challenge. Do not add execution yet.

## 19.3 Docker Runner 提示词

Implement a secure Docker Runner that executes only validated JobSpec objects. Inputs must be mounted read-only, outputs write-only, network disabled by default, CPU and memory limits enforced, logs captured, and artifacts registered after completion. Never execute arbitrary LLM-generated shell commands.

## 19.4 Bulk RNA-seq MVP 提示词

Add the first real bioinformatics capability: bulk RNA-seq differential expression from counts.csv and metadata.csv. Implement input inspection, sample matching, integer count checks, replicate checks, design matrix validation, edgeR or DESeq2 execution through Docker, DEG artifact registration, and validator output. Add a human checkpoint before execution.

# 20. 必须避免的错误

-   一开始就做“万能 Agent”，导致没有任何一条闭环可靠。

-   一开始就接几十个工具、MCP、Kubernetes、Neo4j、复杂消息队列。

-   让 LLM 直接执行任意 shell 命令。

-   把聊天历史当状态，而不是显式 Research State。

-   只检查程序是否运行成功，不检查实验设计和统计合理性。

-   把最新论文当成绝对方法依据，忽略统计学原则和数据适用性。

-   前端做成纯聊天框，导致用户看不到研究状态、决策和证据链。

-   每一步都让用户审批，造成审批疲劳。

-   没有 benchmark，无法判断系统是否真的变可靠。

# 21. Benchmark 设计

| **指标**                  | **含义**                                                 |
|---------------------------|----------------------------------------------------------|
| Planning Accuracy         | 是否正确理解科研问题和分析层级                           |
| Method Selection          | 是否选择适合数据设计的方法                               |
| Execution Success         | 任务是否可复现运行完成                                   |
| QC Detection              | 能否发现坏数据和缺失文件                                 |
| Statistical Correctness   | 是否避免 pseudoreplication、n=1 DE、design matrix 错误等 |
| Biological Interpretation | 解释是否有证据，是否过度因果化                           |
| Evidence Quality          | 证据是否来自方法学共识、benchmark 或高质量论文           |
| Human Intervention Rate   | 人工介入是否集中在关键节点，而不是过多打断               |
| Cost / Latency            | 模型调用和计算成本是否可控                               |

# 22. 版本路线图

| **阶段** | **目标**                            | **范围**                                                                               |
|----------|-------------------------------------|----------------------------------------------------------------------------------------|
| v0.1     | 跑通 bulk RNA-seq 纵向闭环          | counts + metadata → Research Brief → Plan → HITL → edgeR/DESeq2 → Artifact → Validator |
| v0.2     | 完善前端 Research Workspace         | Research Graph、Review Panel、Artifact Detail、Decision History                        |
| v0.3     | 加入 Evidence Agent 和 Critic Agent | 方法证据检索、证据分级、统计/生物学挑战                                                |
| v0.4     | 扩展 scRNA-seq pseudobulk           | Seurat/Scanpy 输入、annotation、pseudobulk、DE、pathway                                |
| v0.5     | 引入 HPC/Nextflow                   | SGE/Slurm backend、workflow engine、resource contract                                  |
| v1.0     | 形成多组学 Research OS              | RNA-seq、scRNA、ATAC、ChIP/CUT&Tag、Spatial、Claim-Evidence Graph                      |

# 23. 参考资料

-   Biomni GitHub: https://github.com/snap-stanford/Biomni

-   Biomni PubMed / PMC: https://pubmed.ncbi.nlm.nih.gov/40501924/ ; https://pmc.ncbi.nlm.nih.gov/articles/PMC12157518/

-   Biomni Stanford: https://biomni.stanford.edu/

-   BioManus / graph-native bioinformatics agent direction: https://arxiv.org/abs/2606.04494

-   LangGraph interrupts and human-in-the-loop: https://docs.langchain.com/oss/python/langgraph/interrupts

-   LangChain HITL docs: https://docs.langchain.com/oss/python/langchain/human-in-the-loop

-   LiteLLM docs: https://docs.litellm.ai/docs/

-   LiteLLM routing/load balancing: https://docs.litellm.ai/docs/routing-load-balancing

-   Model Context Protocol updates: https://blog.modelcontextprotocol.io/posts/2026-07-28/

# 24. 现在立刻要做的清单

1\. Win11 安装 VS Code、Git、Windows Terminal、DBeaver、Codex/Claude Code。

2\. VS Code 安装 Remote SSH、Python、Pylance、Docker、YAML、ESLint、Prettier、GitLens。

3\. Linux 安装 Git、Docker、Docker Compose、uv、Python、Node.js、pnpm、R。

4\. 建立 /home/\<user\>/bioagent 和 /data/bioagent-projects。

5\. 初始化 Git 仓库，第一次 commit 只包含目录结构、README、docker-compose stub。

6\. 启动 PostgreSQL + LiteLLM。

7\. 实现核心 Schema 与单元测试。

8\. 实现 LangGraph 最小 HITL demo。

9\. 再实现 bulk RNA-seq MVP，不要先碰 scRNA-seq 和多组学。

*End of document*
