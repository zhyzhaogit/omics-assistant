# Agentic Bioinformatics Research OS / BioMesh v2.0
## 稳定型、自适应、可验证的生物信息科研智能体系统

**版本：v2.0**  
**日期：2026-09-09**  
**用途：终局架构蓝图 + 当前 MVP 工程规范 + 后续模型升级策略**

---

## 0. 一句话结论

本系统不是“会调用生信软件的聊天机器人”，也不是简单复制 Biomni，而是一个以 **Scientific Governance（科研治理）为稳定核心、Adaptive Intelligence（自适应智能）为可演进层、Deterministic Execution（确定性执行）为可靠底座** 的 Agentic Bioinformatics Research OS。

设计必须同时满足两点：

1. **现在稳定**：当前模型能力不完美，关键科学决策、统计硬约束、工具适用范围、执行环境、数据流和结果验证必须有明确边界。
2. **未来不僵化**：模型未来更强、更弱、供应商变化、本地模型替换或算力架构变化时，不推翻核心系统，只更新 Model Capability Profile、Runtime Policy、Capability 版本和部分策略。

核心原则：

> **不要把当前模型的弱点写死成永久架构，但也不要为了未来的灵活性牺牲今天的稳定性。稳定边界固定，自主策略版本化、可校准、可回滚。**

---

# 1. 项目定位

系统目标不是“任务完成”，而是完成：

```text
Scientific Question
        ↓
Research Contract
        ↓
Research State
        ↓
Evidence Research
        ↓
Scientific Plan
        ↓
Policy / Human Gate
        ↓
Capability Mapping
        ↓
Deterministic Execution
        ↓
Artifact + Provenance
        ↓
Scientific Validation Gates
        ↓
Claim–Evidence Graph
        ↓
Critic / Human Review
        ↓
Scientific Claim
        ↓
Governed Scientific Memory
        ↓
Next Hypothesis
```

最终目标：

> **可追溯、可复现、可验证、可质疑、可回滚的科学推断。**

---

# 2. 明确不做什么

第一阶段不做：

- 万能 AI Scientist；
- 固定几十个 Agent；
- 一开始接几十/上百 MCP 工具；
- Kubernetes、Kafka、Neo4j、Milvus 等重基础设施；
- LLM 直接执行宿主机任意 shell；
- 把聊天历史当科研状态；
- 一次长时间自主运行后只给最终答案；
- 把 exit code=0 当科学正确；
- 同时支持 bulk RNA、scRNA、ATAC、ChIP、Spatial、WGS 等所有组学；
- 没有 benchmark 就训练自有模型；
- 没有软件闭环就推进湿实验自动化。

---

# 3. 从现有前沿方案得到的核心判断

## 3.1 动作空间比 Prompt 更重要

工具、方法、数据库必须结构化：

```text
Data Type
  ↓
Scientific Operation
  ↓
Candidate Capability
  ↓
Tool / Method
  ↓
Execution Environment
  ↓
Validation Rule
```

## 3.2 规划与执行分离

Scientific Plan 决定：

- 为什么做；
- 做什么；
- 统计单位；
- 研究假设；
- 结论边界。

Execution 只负责：

- 容器；
- 参数；
- CPU/RAM；
- 输入输出；
- 日志；
- 产物。

## 3.3 独立验证必需

典型科学错误包括：

- n=1 正式 DE；
- pseudoreplication；
- design matrix 不满秩；
- batch 与 biology 混淆；
- genome build / annotation 错；
- pairing 丢失；
- 统计单位错误；
- correlation→causation；
- marker 表达→依赖性；
- 稀有群过度外推。

所以 Validator 不能只是“检查程序跑没跑”。

## 3.4 长任务必须持久化

必须有：

- Research State；
- durable checkpoint；
- artifact lineage；
- decision log；
- failure recovery；
- fork / rollback；
- structured memory。

## 3.5 Multi-agent 是策略，不是身份

优先级：

```text
Deterministic code
→ Single model
→ Planner + Critic
→ Multi-agent + Human
```

---

# 4. v2.0 总设计：Stable Core + Adaptive Runtime

## 4.1 Stable Core

无论未来模型多强，都保留：

- Research Contract；
- Research State；
- Dataset Manifest；
- Decision Log；
- Artifact Provenance；
- Evidence；
- Claim–Evidence Graph；
- Validation Rules；
- Security / Data Classification；
- Benchmark；
- Audit Trail。

这些属于科研治理，不是为了补模型弱点。

## 4.2 Adaptive Runtime

允许变化：

- Agent 数量；
- planning depth；
- retrieval depth；
- critic 是否启用；
- reasoning budget；
- checkpoint 数量；
- autonomy level；
- model choice；
- tool restriction；
- retry depth；
- human involvement。

这些必须由 **Versioned Runtime Policy** 控制，不能由模型自由改变。

---

# 5. 稳定性优先原则

v0.1 默认采取保守策略：

- 固定有限流程；
- 强 Pydantic Schema；
- deterministic hard rules；
- 关键节点人工确认；
- validated Capability 白名单；
- Docker 沙箱；
- 禁止任意 shell；
- 禁止模型修改生产策略；
- 禁止模型自行提高自主权限；
- 禁止未验证经验升级为通用规则。

未来模型升级流程：

```text
New Model
  ↓
Offline Benchmark
  ↓
Model Capability Profile
  ↓
Policy Simulation
  ↓
Regression Test
  ↓
Human Review
  ↓
Staging
  ↓
Production
```

性能下降则 rollback。

---

# 6. 总体分层架构

```text
L0  Research Workspace
    Project / Graph / Review / Artifact / Dialogue

L1  Scientific Governance
    Research Contract / State / Decision / Risk / Security

L2  Adaptive Intelligence
    Scientist / Evidence / Critic / Policy Router /
    Model Capability Profile / Autonomy Policy

L3  Capability Layer
    Capability Registry / Skill Registry /
    Native Adapter / MCP Adapter / Validation Contract

L4  Deterministic Execution
    JobSpec / Docker Runner / Workflow Engine / HPC Backend

L5  Scientific Data & Memory
    Dataset / Artifact / Evidence / Claim / Governed Memory

L6  Validation / Audit / Benchmark
    Computational / Statistical / Biological /
    Claim / Reproducibility
```

---

# 7. Research Contract

Research Contract 表达科学推断边界。

```yaml
research_contract:
  project_id: COPD_001

  primary_question:
    "Which genes and pathways differ between COPD and controls?"

  study_type:
    observational

  experimental_unit:
    patient

  biological_replicate:
    patient

  comparison:
    COPD_vs_Control

  outcome:
    gene_expression

  covariates:
    - age
    - sex

  known_batches:
    - sequencing_batch

  inference_level:
    association

  forbidden_claim_types:
    - direct_causation

  minimum_requirements:
    biological_replicates_per_group: 2

  required_validation:
    - sample_metadata_match
    - biological_replication
    - design_matrix_full_rank
    - multiple_testing_control

  decision_rights:
    exclude_sample: human_required
    modify_primary_contrast: human_required
    routine_plotting: autonomous
```

---

# 8. Research State

```yaml
project_id:
research_question:
current_stage:

datasets: []
hypotheses: []
decisions: []
open_questions: []
risks: []
artifacts: []
evidence_refs: []
claims: []

active_plan:
active_branch:
checkpoint_id:

state_version:
last_updated:
```

所有 Agent 共用同一 Research State，不允许各自隐式维护项目理解。

---

# 9. Dataset Manifest / Scientific Data Object

```yaml
dataset_id:

modality:
  bulk_rna_seq

data_type:
  gene_count_matrix

organism:
  Homo sapiens

genome_build:
  GRCh38

annotation:
  GENCODE_v49

sample_count:
  15

experimental_unit:
  patient

paired:
  false

groups:
  COPD: 8
  Control: 7

covariates:
  - age
  - sex

batch_variables:
  - sequencing_batch

source:
  local_upload

files:
  - path:
    sha256:

sensitivity:
  INTERNAL

validation_status:
  PENDING

parents: []
created_at:
```

未来 RNA/scRNA/ATAC/ChIP/Spatial/WGS 都继承统一 Scientific Data Object。

---

# 10. Evidence System

Evidence 不是普通 RAG chunk。

```yaml
evidence_id:
source_type:
title:
doi:
pmid:
year:

evidence_type:
  guideline | benchmark | method | review | application | preprint

statement:
supports_claims: []
contradicts_claims: []

limitations: []

peer_reviewed:
retracted:
superseded_by:

retrieved_at:
last_verified_at:

scope:
confidence:
```

证据优先级：

1. 方法学硬约束；
2. guideline / consortium；
3. benchmark / systematic comparison；
4. 方法论文；
5. 强应用论文；
6. 普通同行评议；
7. preprint；
8. 非正式来源。

原则：**新 ≠ 更正确。**

---

# 11. Claim–Evidence Graph

科学结论必须成为对象。

```yaml
claim_id:

statement:
  "VNN1 expression is associated with inflammatory programs in COPD."

claim_type:
  association

supporting_evidence:
  - artifact_id: DEG_001
  - artifact_id: GSEA_004
  - evidence_id: PMID_xxx

contradictory_evidence:
  - evidence_id: PMID_yyy

effect:
  logFC:
  confidence_interval:
  fdr:

confidence:
  moderate

limitations:
  - observational study
  - no perturbation experiment

allowed_inference:
  association

forbidden_upgrade:
  causation
```

最终报告从 Claim–Evidence Graph 渲染，而不是让 LLM 自由发挥。

---

# 12. Governed Scientific Memory

四类记忆：

### Working Memory
当前 State、计划、任务、checkpoint。

### Episodic Memory
历史项目、失败轨迹、人类反馈。

### Semantic Memory
文献、数据库、知识图谱、已验证事实。

### Procedural Memory
Capability、Skill、SOP、Workflow、Validation Rules。

任何长期记忆必须带 Scope：

```yaml
memory_id:
memory_type:
statement:

source:
project_scope:
organism:
assay:
condition:

generalizable:
confidence:

created_at:
validated_at:
valid_until:

approved_by:
superseded_by:
```

例如某项目使用线粒体比例 20%，只能记录为：

```yaml
statement:
  "20% mitochondrial threshold was used in project X"
generalizable:
  false
```

不能自动变成全局规则。

---

# 13. Capability Registry

```yaml
capability_id:
version:

status:
  experimental | validated | deprecated

domain:
operation:

input_schema:
output_schema:

scientific_requirements:
assumptions:
invalid_when:

tool:
tool_version:

container:
container_digest:

reference_dependencies:

license:
network_policy:

resource_profile:

failure_modes:
retry_policy:

validation_rules:
evidence_output:
benchmark_results:

approved_for_autonomous_use:
deprecated_by:
```

Capability 生命周期：

```text
Discovered
→ Experimental
→ Sandbox Tested
→ Benchmark Passed
→ Human Reviewed
→ Validated
→ Production
→ Deprecated
```

新模型提出新方法时，不直接进入生产。

---

# 14. Agent 运行策略

逻辑角色保留：

- Orchestrator；
- Scientist；
- Evidence；
- Execution；
- Critic。

但不固定每次都跑五个 Agent。

v0.1 默认：

```text
Scientific Planning
→ Scientist

Evidence
→ Evidence Agent

Execution
→ Deterministic Runner

Validation
→ Deterministic Validators

High-risk Interpretation
→ Critic + Human
```

未来：

```text
Task
  ↓
Risk Assessment
  ↓
Model Capability Profile
  ↓
Runtime Policy
  ↓
Direct / Structured / Team Mode
```

---

# 15. Model Capability Profile

```yaml
model_id:
provider:
version:

scientific_reasoning:
bioinformatics_planning:
statistical_reasoning:
coding:
tool_use:
evidence_retrieval:
citation_accuracy:
structured_output:
long_horizon:
self_correction:

cost:
latency:

last_benchmark_date:
benchmark_version:
```

能力分数只能来自本系统 benchmark，不使用厂商宣传。

---

# 16. Risk & Autonomy

风险：

```text
R0 deterministic / no scientific consequence
R1 reversible low-risk
R2 method / parameter decision
R3 sample exclusion / design / major interpretation
R4 major claim / sensitive data / irreversible action
```

默认：

| Risk | Default |
|---|---|
| R0 | Auto |
| R1 | Auto + log |
| R2 | Auto or soft review |
| R3 | Human checkpoint |
| R4 | Mandatory approval |

Autonomy：

```text
Level 0 Manual
Level 1 Recommendation
Level 2 AI Plan + Human Approval
Level 3 Autonomous Low-risk
Level 4 Autonomous except Major Scientific Decisions
Level 5 Highly Autonomous
```

实际 autonomy 由：

```text
Model Capability
× Task Risk
× Data Sensitivity
× Benchmark Confidence
× Policy Version
```

决定。

---

# 17. Human-in-the-loop

支持：

- Approve；
- Modify；
- Ask Why；
- Compare Alternatives；
- Challenge；
- Fork；
- Rollback；
- Stop；
- Sensitivity Analysis。

默认 checkpoint：

1. Research Contract；
2. Scientific Plan；
3. 高风险样本排除；
4. Major Interpretation；
5. Final Claim。

避免每一步审批。

---

# 18. Failure Model

必须区分两类失败。

## Execution Failure

- command error；
- OOM；
- timeout；
- corrupted file；
- network；
- dependency；
- missing output。

处理：

```text
retry / substitute / resource adjustment / resume / human escalation
```

## Scientific Strategy Failure

- no biological replication；
- confounded design；
- assumptions violated；
- question cannot be answered；
- evidence contradiction；
- reference mismatch；
- statistical unit invalid。

处理：

```text
STOP current plan
→ Replan scientific strategy
→ Downgrade claim if necessary
→ Human review
```

策略失败绝不能简单“换个工具重试”。

---

# 19. Retry Policy

```yaml
retry_policy:
  max_attempts: 3
  require_strategy_change: true
```

每次重试必须记录：

- failure class；
- root cause；
- changed tool/model/parameter/resource；
- expected improvement。

无信息增益则停止自动重试。

---

# 20. Scientific Validation Gates

## Computational Validator

- exit code；
- output existence；
- file readability；
- checksum；
- format；
- software version；
- container digest。

## Statistical Validator

- biological replication；
- experimental unit；
- sample matching；
- pairing；
- design rank；
- confounding；
- model assumptions；
- multiple testing；
- effect size；
- convergence。

## Biological Validator

- annotation evidence；
- marker consistency；
- pathway consistency；
- known biology；
- contradictions；
- rare population instability。

## Claim Validator

- association→causal overclaim；
- unsupported mechanism；
- missing evidence pointer；
- contradiction omitted；
- confidence inflated；
- limitations omitted。

硬规则优先 deterministic：

```text
replicates < minimum → HARD FAIL
sample ID mismatch → HARD FAIL
design matrix rank deficient → HARD FAIL
invalid count values → HARD FAIL
missing required FDR → FAIL
```

---

# 21. Artifact & Provenance

```yaml
artifact_id:
artifact_type:

path:
sha256:

derived_from: []

job_id:
capability_id:
capability_version:

software:
software_version:
container_digest:

parameters:
command_hash:

code_commit:
random_seed:

reference_genome:
annotation_version:

execution_backend:

validation_status:
validation_version:

created_at:
```

完整链：

```text
Scientific Claim
→ Evidence / Artifact
→ Statistical Result
→ Job
→ Capability Version
→ Software / Container
→ Code Commit
→ Reference Genome
→ Input Artifact
→ Raw Dataset
```

---

# 22. Data Classification

Schema 从第一版保留：

```text
PUBLIC
INTERNAL
SENSITIVE
RESTRICTED
```

默认路由：

```text
PUBLIC → cloud allowed
INTERNAL → configurable
SENSITIVE → local preferred / restricted cloud
RESTRICTED → local only
```

模型调用前必须检查 sensitivity。

---

# 23. 执行安全

禁止：

```python
subprocess.run(llm_generated_string, shell=True)
```

正确：

```text
Planner
→ Structured JobSpec
→ Policy Validator
→ Capability Validator
→ Docker Runner
```

JobSpec：

```yaml
job_id:

capability_id:
capability_version:

image:
command: []

inputs: []
outputs: []

cpu:
memory_gb:
gpu:

network: false
timeout_minutes:

working_dir:

input_mount: read_only
output_mount: writable

retry_policy:
risk_level:
```

---

# 24. 资源调度

## Model Router
- provider；
- role；
- fallback；
- cost；
- latency；
- sensitivity；
- Model Capability Profile。

## Compute Router
v0.1 只支持 Linux Docker。

后续：

- Local；
- SGE；
- Slurm；
- Cloud；
- Kubernetes。

## Environment Resolver
锁定：

- software；
- version；
- container；
- genome；
- annotation；
- database version。

---

# 25. Win11 + Linux 双机开发

## Win11
- VS Code；
- Windows Terminal；
- Git；
- Codex；
- Claude Code；
- DBeaver；
- Browser。

VS Code 扩展：

- Remote SSH；
- Python；
- Pylance；
- Docker；
- YAML；
- GitLens；
- ESLint；
- Prettier；
- R。

## Linux
- Ubuntu / Debian；
- Git；
- Docker / Compose；
- uv；
- Python；
- Node.js；
- pnpm；
- R。

Linux 定位：

> Agent Control Plane + Bioinformatics Execution Node

---

# 26. 当前技术栈

| Module | v0.1 |
|---|---|
| IDE | VS Code |
| AI Coding | Codex + Claude Code |
| Backend | FastAPI |
| Schema | Pydantic |
| Runtime | LangGraph |
| DB | PostgreSQL |
| Vector | pgvector（必要时） |
| Model Gateway | LiteLLM |
| Execution | Docker |
| Frontend | Next.js + TypeScript |
| Graph UI | React Flow |
| Python Env | uv |
| DB GUI | DBeaver |
| VCS | Git + GitHub |

暂不使用：

- Kubernetes；
- Neo4j；
- Milvus；
- Kafka；
- RabbitMQ；
- Airflow；
- full AutoGen；
- 大规模 MCP；
- Elasticsearch。

---

# 27. Repository Structure

```text
bioagent/
├── apps/
│   ├── api/
│   └── web/
├── core/
│   ├── governance/
│   │   ├── research_contract.py
│   │   ├── research_state.py
│   │   ├── risk.py
│   │   └── policy.py
│   ├── data/
│   │   ├── dataset.py
│   │   ├── artifact.py
│   │   ├── evidence.py
│   │   ├── claim.py
│   │   └── memory.py
│   └── models/
│       └── capability_profile.py
├── agents/
│   ├── orchestrator/
│   ├── scientist/
│   ├── evidence/
│   ├── critic/
│   └── execution/
├── capabilities/
│   ├── bulk_rna/
│   └── common/
├── runner/
│   ├── docker_runner.py
│   ├── job_manager.py
│   ├── retry.py
│   └── resource_router.py
├── validators/
│   ├── computational/
│   ├── statistical/
│   ├── biological/
│   └── claims/
├── policies/
│   ├── runtime_v0_1.yaml
│   ├── autonomy_v0_1.yaml
│   └── security_v0_1.yaml
├── benchmarks/
├── migrations/
├── tests/
├── projects/
├── docker-compose.yml
├── pyproject.toml
└── .env
```

---

# 28. PostgreSQL 核心对象

```text
projects
research_contracts
research_states
datasets
runs
checkpoints
decisions
capabilities
jobs
artifacts
evidence
claims
claim_evidence
validation_results
model_profiles
policy_versions
audit_events
```

---

# 29. LangGraph v0.1

```text
START
→ create_research_contract
→ inspect_dataset
→ validate_contract
→ evidence_research
→ build_research_brief
→ build_scientific_plan
→ scientific_plan_gate
→ human_review_if_required
→ map_capabilities
→ build_job_specs
→ execute
→ validate_execution
→ validate_statistics
→ if execution failure: retry
→ if scientific failure: replan
→ interpret
→ build_claims
→ validate_claims
→ critic_if_required
→ human_final_review
→ register_memory_candidates
→ END
```

---

# 30. 稳定性安全包络

v0.1 固定：

- Research Contract 必须创建；
- Scientific Plan 结构化；
- 正式 DE 必须满足 biological replication；
- execution 只能使用 approved Capability；
- LLM 不能新增 production capability；
- LLM 不能修改 runtime policy；
- LLM 不能绕过 mandatory checkpoint；
- LLM 不能自行提高 autonomy；
- LLM 不能把一次项目经验升级成 general rule。

**Adaptive ≠ Unbounded。**

允许在 validated capabilities 之间选择，不允许绕过 scientific hard constraints。

---

# 31. MVP：第一条纵向闭环

第一版只做：

```text
bulk RNA-seq count matrix + metadata
```

输入：

- counts.csv；
- metadata.csv；
- research question。

输出：

- Dataset validation；
- Research Contract；
- Research Brief；
- Scientific Plan；
- Human Review；
- edgeR / DESeq2；
- DEG；
- QC；
- pathway；
- Artifact lineage；
- Validation report；
- Evidence-backed claims；
- Decision history。

必须测试：

- sample mismatch；
- duplicated sample；
- non-integer count；
- negative count；
- empty library；
- n=1/group；
- insufficient replication；
- confounded design；
- rank deficient design；
- pairing inconsistency；
- missing covariate；
- invalid contrast；
- missing FDR；
- overclaim。

---

# 32. Benchmark：三层评测

## Task-Level
- 是否完成；
- 方法是否正确；
- 是否回答研究问题。

## Trajectory-Level
- 是否走错路径；
- 是否忽略风险；
- 是否错误删样本；
- 是否无效重试；
- 是否绕 checkpoint；
- 是否越权使用 Capability。

## Artifact-Level
- 文件正确；
- 统计正确；
- provenance 完整；
- effect size / FDR 正确；
- 可复现。

---

# 33. 模型升级与降级

## 模型更强

可以减少：

- Agent 数量；
- planning 分解；
- critic；
- retrieval breadth；
- checkpoint；
- reasoning handoff。

但始终保留：

- Contract；
- State；
- Artifact；
- Provenance；
- Validation；
- Evidence；
- Audit。

目标：

> **模型越强，runtime 越薄；科研治理不消失。**

## 模型更弱

增加：

- 更小子任务；
- 更严格 Schema；
- 更多 deterministic rules；
- 更严格 Capability；
- 更多 checkpoint；
- 更强独立 critic；
- 更低 autonomy；
- 更多人工复核。

---

# 34. Runtime Policy 版本化

例如：

```text
runtime_v0.1
runtime_v0.2
runtime_v1.0
```

新模型或新策略：

```text
Benchmark
→ Regression Test
→ Compare Baseline
→ Human Review
→ Staging
→ Production
```

任何失败均可回滚。

系统绝不允许模型自行修改 production policy。

---

# 35. Frontend

最终不是 ChatGPT clone。

## Project Overview
Question / Contract / Dataset / Hypothesis / Stage / Risk / Decisions

## Research Graph
Data → QC → Plan → Execution → Validation → Claim

## Review Panel
Recommendation / Why / Evidence / Alternatives / Risk / Confidence / Approve / Modify / Challenge / Fork

## Artifact Detail
Result / Code / Logs / Software / Parameters / Provenance / Validation

## Dialogue
仅辅助入口。

---

# 36. 实际开发顺序

## Phase 0 — Core Governance
实现：

- ResearchContract；
- ResearchState；
- DatasetManifest；
- Decision；
- Artifact；
- JobSpec；
- ValidationResult；
- PolicyVersion；
- tests。

## Phase 0.1 — HITL
实现：

```text
question → contract → plan → interrupt → approve → resume
```

## Phase 0.2 — Docker Runner
实现：

- read-only input；
- writable output；
- network off；
- CPU/RAM limit；
- logs；
- JobSpec validation。

## Phase 0.3 — Bulk RNA Input Inspection
实现 sample/count/design 检查。

## Phase 0.4 — edgeR / DESeq2
实现 Capability + container + DEG + provenance。

## Phase 0.5 — Scientific Validation Gate
先做 deterministic computational/statistical/claim validators。

## Phase 0.6 — Evidence Agent
PubMed / Europe PMC / Crossref + Research Brief。

## Phase 0.7 — Critic
仅用于高风险解释、矛盾证据和低置信决策。

## Phase 0.8 — Frontend
再做 Project / Review / Research Graph / Artifact。

---

# 37. 路线图

## v0.1
可靠跑通 bulk RNA。

## v0.2
完整 Research Workspace + HITL。

## v0.3
Evidence + Critic + Claim–Evidence。

## v0.4
Governed Scientific Memory 初版。

## v0.5
scRNA pseudobulk。

## v0.6
Nextflow + HPC / SGE / Slurm。

## v0.7
MCP Registry + 更多 Capability。

## v0.8
Multi-omics Data Object。

## v0.9
Model Capability Profile 自动 benchmark。

## v1.0
RNA / scRNA / ATAC / ChIP / CUT&Tag / Spatial 多组学 Research OS。

## v2+
湿实验适配、主动学习、自训练模型、组织级科研基础设施。

---

# 38. 对 BioMesh 终局蓝图的吸收与修正

保留：

- unified action space；
- planning / execution decoupling；
- independent validation；
- long-term memory；
- evidence grounding；
- deterministic workflow；
- adaptive collaboration；
- audit；
- private/local deployment。

修正：

1. Multi-agent 不作为产品核心，而作为 runtime policy。
2. Memory 不做普通向量记忆，而做 Governed Scientific Memory。
3. MVP 不同时上 Neo4j/Milvus/Kafka/AutoGen/大规模 MCP。
4. Capability Registry 不是封闭白名单，而是带生命周期和可信度等级。
5. 自适应不等于自由运行，必须被 Policy Boundary 限制。
6. 模型未来变强时减少中间层，但 Scientific Governance 永久存在。

---

# 39. 开发纪律

1. 每个模块有测试。
2. 每个 scientific hard rule 尽可能写成 deterministic test。
3. AI 大改代码前后必须 git diff。
4. Runtime Policy 必须版本化。
5. 模型替换必须 benchmark。
6. Capability 必须有 version。
7. Artifact 必须有 hash。
8. Claim 必须有 evidence pointer。
9. 高风险 Decision 必须有 rationale。
10. Retry 必须记录原因和策略变化。
11. Failure 必须区分 execution / scientific strategy。
12. 不能因为“模型建议”直接修改 scientific hard gate。

---

# 40. 第一条开发提示词

```text
You are the lead engineer for an Agentic Bioinformatics Research OS.

Build the system as a stable scientific governance platform with an adaptive but strictly bounded AI runtime.

The permanent core must be model-agnostic and include:
ResearchContract, ResearchState, DatasetManifest, Decision,
Artifact/Provenance, ValidationResult, Evidence, Claim,
Capability, ModelCapabilityProfile and PolicyVersion.

Use:
- FastAPI + Pydantic
- LangGraph for durable state/checkpoints/HITL
- PostgreSQL
- LiteLLM
- Docker as the only execution backend for v0.1
- uv for Python dependency management
- Next.js later, not as the first dependency

Critical architectural rules:
1. Do not implement a generic chatbot.
2. Do not allow arbitrary LLM-generated host shell execution.
3. Scientific hard constraints must be deterministic where possible.
4. Separate execution failures from scientific-strategy failures.
5. Do not hard-code a permanent multi-agent topology.
6. Agent count, critic usage, planning depth and checkpoints belong to versioned runtime policy.
7. The model may operate only inside approved policy and capability boundaries.
8. The model must never modify production policy, validation rules or autonomous privileges by itself.
9. Every scientific claim must be traceable to artifacts and/or external evidence.
10. Every artifact must have provenance.
11. Every capability must be versioned and have assumptions, invalid_when rules, validators and lifecycle status.
12. Do not add Kubernetes, Neo4j, Milvus, Kafka, AutoGen or large-scale MCP until the bulk RNA-seq vertical slice is stable.

First implementation target:
Create the repository structure and implement typed Pydantic models plus tests for:
ResearchContract,
ResearchState,
DatasetManifest,
Decision,
Artifact,
Evidence,
Claim,
Capability,
JobSpec,
ValidationResult,
ModelCapabilityProfile,
PolicyVersion.

Then implement a minimal LangGraph:
create_contract
→ build_plan
→ policy_gate
→ human_interrupt
→ approve
→ resume
→ end.

Do not add bioinformatics execution yet.

Keep modules small, typed, testable and versioned.
```

---

# 41. 最终设计哲学

系统长期壁垒不是：

- Prompt；
- 某个 LLM；
- Agent 数量；
- 工具数量。

而是：

```text
Research Contract
+
Scientific State
+
Governed Scientific Memory
+
Capability Lifecycle
+
Validation Gates
+
Claim–Evidence Provenance
+
Benchmark
+
Versioned Runtime Policy
```

### 模型弱时
系统通过结构、规则、工具、checkpoint 和 human review 兜底。

### 模型强时
系统减少不必要的 Agent、检索、审批和分解，不阻碍模型能力。

### 模型更换时
重新 benchmark，更新 Model Capability Profile 和 Runtime Policy。

### 模型退化、成本受限或只能本地部署时
降低 autonomy，加强 deterministic pipeline 和 human review。

长期目标不是：

> “设计一个最聪明的 Agent。”

而是：

> **设计一个能够长期管理不同能力 AI 科学家，并保证科研行为可追踪、可验证、可复现、可升级的 Scientific Research Operating System。**

---

# 42. 当前立即执行清单

1. Win11：VS Code、Git、Windows Terminal、DBeaver、Codex、Claude Code。
2. Linux：Git、Docker、Docker Compose、uv、Python、Node.js/pnpm、R。
3. 建立：
   ```text
   /home/<user>/bioagent
   /data/bioagent-projects
   ```
4. 初始化 Git。
5. 第一版只启动 PostgreSQL + LiteLLM。
6. 实现 v2.0 核心 Schema。
7. 建立 runtime policy v0.1。
8. 建立 LangGraph HITL demo。
9. 建立 Docker Runner。
10. 再进入 bulk RNA-seq 纵向闭环。

---

# 43. 当前阶段最终判断

当前最佳路线不是继续扩大架构，而是：

> **用 v2.0 作为长期设计约束，用极小、严格、可审计的 v0.1 验证核心假设。**

核心假设：

> **AI 是否能够在明确 Research Contract、受控 Capability、独立 Validation、完整 Provenance 和关键人工审查下，稳定完成一个真实生物信息分析项目。**

如果成立，再扩 scRNA、多组学、HPC、MCP、长期记忆、KG 和湿实验。

如果不成立，继续增加 Agent 和工具没有意义。

---

## 最终一句话定义

> **Agentic Bioinformatics Research OS 是一个以科研契约、显式状态、证据链、可复现执行和独立验证为稳定底座，并通过版本化策略在不同模型能力、任务风险和数据敏感度下动态调整自主度的生物医学科研智能体操作系统。**
