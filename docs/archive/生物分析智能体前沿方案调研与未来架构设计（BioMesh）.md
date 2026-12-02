# 生物分析智能体前沿方案调研与未来架构设计（BioMesh）

> 部分内容由豆包生成
> 
> 

# 执行摘要

## 调研背景与材料范围

本报告是「生物分析智能体」方向的最终交付文档，整合四路工作成果：①国外（以欧美为主、日本 Sakana 作参照）开源/学术方案调研；②中国大陆商业化平台调研；③2024–2026 年前沿论文综述（共 69 篇，每篇 arXiv ID/DOI 均经独立核验）；④在上述事实基础上完成的下一代架构设计 BioMesh。调研事实基准日为 2026\-09\-08，架构设计基准日为 2026\-09\-09；GitHub Star/Fork/活跃度均为 2026\-09\-08 通过 GitHub REST API 实测，随时间变化。

全文严格区分两类信息：**【已查证事实】**来自同行评议论文、上市公司年报/公告、官方文档/README、权威媒体；**【厂商宣称】**来自公司通稿、融资稿与自述（如「全球首个」「唯一产业化」「服务客户数」等），不作为事实结论背书。凡系统检索后无可靠公开来源者，明确标注「未找到公开证据」，不做推测。

## 核心发现

1. **赛道阶段已切换**：行业从「单工具调用 demo」进入「统一环境 \+ 通用科研 agent」阶段。旗舰是斯坦福 Biomni（Science 2026，Apache\-2\.0，约 3\.9k stars，日均级活跃），它先用动作发现 agent 从 25 个领域数万篇论文反向挖掘工具/数据库/协议构建统一执行环境，再以 CodeAct \+ ReAct（LangGraph 编排）完成 template\-free 任务。

2. **两条架构主线收敛**：①「统一大环境 \+ 单主 code\-act agent \+ RAG/反思」（Biomni、CellVoyager、ChemCrow），胜在覆盖面；②「角色化多 agent 辩论/演化」（Google co\-scientist、MIT SciAgents、CellForge），胜在假设质量但 token 成本高、收敛慢。Google 系（co\-scientist、AMIE、Med\-Gemini）全部闭源，可复现主体在欧美学术开源派。

3. **能力基线仍很低、评测先行是共识**：BixBench 上 2025 年初最强闭源模型 Claude 3\.5 Sonnet 开放式生信任务准确率仅约 17%、GPT\-4o 仅 9%；研究级 BixBench3（20 任务/138 产物）13 个前沿模型最高仅 0\.48 分，且「数据越大越差」；Sakana AI Scientist 第三方复现 42% 实验代码跑不通。长程规划、幻觉、大数据量处理是公认短板。

4. **湿实验闭环最早落地但门槛高、开源不完整**：化学侧 Coscientist（Nature 2023）只开放简化实现；生物侧成熟闭环主要在产业界且闭源——晶泰科技 multi\-agent 调度机器人合成写入上市公司年报，华大智造 PrimeGen 四智能体闭环登 Nature Biomedical Engineering。学术开源湿实验闭环均处早期。

5. **记忆是全行业明显短板**：绝大多数项目只有会话内上下文 \+ RAG，显式长期记忆仅 MIT SciAgents（ChromaDB \+ teachability）等极少数；没有项目把「生物知识图谱\-向量混合长期记忆」作为标配——这是最重要的差异化机会点。

6. **国内「真 Agent」分三档**：第一档为 Agent 调度真实物理实验且有论文/年报硬证据（晶泰、华大智造 PrimeGen、Bota SAION、英矽 OpenClaw）；第二档为 LLM 编排自有计算工具/知识库的软件 Agent（百图发现助手、剂泰 ALAN、深势 SciMaster、水木 ChatDD\+Skills、望石 MolVortex、阿里达摩灵枢、医渡、华大基因 GeneT 等）；第三档是名为智能体实为工具/流程或仅内部能力（华为云 AI4S、腾讯 iDrug、百度 HelixFold、星亢原/未知君/燧坤/衍进）。国内平台开放可得性普遍偏低，独立评测困难是最大可验证性风险。

7. **模型路线分野清晰**：国外旗舰高度绑定 Claude/GPT/Gemini，但「本地可部署」正成为开源标配（Ollama/SGLang/OpenAI 兼容端点），且 Biomni\-R0（Qwen\-32B 基座，agent 交互数据 RL）、FutureHouse Aviary 证明可用轨迹训练专用小模型；国内主流是「自研垂域 \+ 纳管 DeepSeek/Qwen 开源」或「专通融合」，合规驱动私有化。

8. **论文侧 12 个主题共同指向同一组工程结论**：动作空间工程化、规划/执行双环、证据逐句接地、确定性工作流引擎、KG\-向量混合记忆、按复杂度自适应组队、自主度连续谱与人在关键门。

## BioMesh 一句话定位

**BioMesh（Biomedical Multi\-agent Mesh，生物医学智能体网状架构）**是一套「统一动作空间 \+ 动态组队多智能体 \+ 三类长期记忆 \+ 确定性工作流引擎 \+ 干湿双闭环 \+ 全程证据接地与评测治理」的生物医学分析智能体平台，把「会聊天的模型」升级为「可复现、可审计、能进化、能做湿实验闭环的数字科研团队」。

五个核心主张逐条对应被调研证实的行业短板：①动作空间是第一竞争力且必须持续自动生长；②规划与执行解耦为双环、验证环独立于生成环；③记忆是标配基础设施而非外挂；④一切事实性结论必须证据接地、一切计算必须可复现；⑤自主度是连续谱，人在关键门、合规在底座。

# 国外开源/学术方案调研

## 总体格局：八条关键结论

1. **旗舰 Biomni 定义了「统一环境 \+ 通用 agent」范式**，是目前开源生态最完整、活跃度最高的生物医学通用 agent。

2. **「多 agent 辩论/演化」是第二条主线**，代表 Google AI co\-scientist（6 子 agent 锦标赛演化）与 MIT SciAgents（AutoGen \+ 本体知识图谱）；Google 系全闭源，仅 MedGemma 开放权重。

3. **化学/湿实验闭环最早落地**：CMU Coscientist 与 Rochester ChemCrow 是奠基工作，但开源均不完整且目前低活跃/停更。

4. **评测先行、能力仍弱**：BixBench、MLAgentBench、ScienceAgentBench、CellBench、BioPlanner\(BioProt\)、Biomni\-Eval1、BioAgent Bench、scBench 构成评测矩阵。

5. **单细胞是垂直 agent 最拥挤赛道**：斯坦福 CellVoyager（Nature Methods 2026）、耶鲁 CellForge/scAgents 为代表，同名项目极多且不少来自中国团队，需甄别。

6. **记忆机制普遍薄弱**：普遍只有会话上下文 \+ RAG，长期/跨会话记忆仅极少数项目具备。

7. **模型依赖闭源前沿 LLM，但本地可部署成标配**；Biomni\-R0、Aviary 代表「agent 轨迹反哺训练专用小模型」路线。

8. **通用代码/科研 agent 是方法论底座而非生物专用**：SWE\-agent 的 ACI 成为几乎所有生信 code\-act agent 的执行范式来源；Sakana 证明全自动写论文可行但复现质量差，生物领域尚无同等级全自动系统。

## 旗舰深度调研：Biomni

### 出品方与论文脉络【论文证实】

Biomni 由斯坦福大学计算机系 SNAP 实验室牵头（一作 Kexin Huang，通讯 Jure Leskovec），合作方包括 Genentech、Arc Institute、斯坦福医学院、华盛顿大学、普林斯顿、UCSF。预印本 bioRxiv 2025\.05\.30\.656746（2025\-06，PMID 40501924）；正式版 **Science 393, eadz4351（2026\-07\-09 在线，DOI: 10\.1126/science\.adz4351，PMID 42424436）**，标题「Autonomous biomedical research with an artificial intelligence agent」；另有自研模型 Biomni\-R0 技术报告。

**重要勘误**：Biomni 与未来生命研究所（FLI）/FutureHouse 无直接隶属关系；FLI 资助的 FutureHouse（PaperQA2/Crow/BixBench 出自该机构）是另一项目，人员生态有交集但不可混淆。

### 架构范式：两阶段、单主 agent \+ 辅助 agent

- **Action Discovery Agent（离线建环境阶段）**：从 25 个生物医学领域数万篇论文自动挖掘工具、数据库、实验协议，构建统一 agentic 环境 Biomni\-E1。Science 论文版 E1 含 68 个专业数据库、108 个软件包、82 个工具【论文数据，二手转引，以论文原文表格为准】；当前 GitHub 版按 18 个生物学子领域组织，数据湖约 11GB【官方 README】。

- **A1 通用主 agent（在线执行阶段）**：构建于 CodeAct 框架，先输出编号列表式计划，再以「代码即动作」在交互环境执行；代码层 react\.py 为 ReAct 范式，用 LangGraph 做工作流图编排、LangChain 做 LLM 集成，含推理、工具调用、检索、自我批评回路；无预定义模板（template\-free）；支持 MCP 外接工具，也可把自身暴露为 MCP server。

- **辅助组件**：ToolRetriever（LLM 解析 query、从注册表选资源）、qa\_llm（数据库查询独立 LLM 包装，主推理与检索 LLM 可分别配置）。

### 工具生态、模型与记忆

schema\_db 含 25\+ 个 pickle 化 API schema（cBioPortal、ClinVar、dbSNP、Ensembl、GEO、gnomAD、GWAS Catalog、InterPro、UniProt、Open Targets 等）；分析工具覆盖 18 个领域模块；执行环境为 Python \+ R 包生态 \+ CLI 生信工具，提供 Gradio Web UI、可导出执行轨迹 PDF；Know\-How Library 精选实验协议/最佳实践/排障指南做 RAG，并记录作者、授权、可否商用。LLM\_SOURCE 支持 OpenAI、Azure、Anthropic、Gemini、Bedrock、Groq、Ollama 与任意 OpenAI 兼容端点（SGLang/vLLM），文档默认 Claude Sonnet 4/4\.5。自研 **Biomni\-R0** 以 Qwen\-32B 为基座、用 agent 交互数据做 RL，权重开放（HuggingFace biomni/Biomni\-R0\-32B\-Preview），SGLang 本地启动，支持完全本地部署。记忆方面：仅有会话内 ReAct state（可存 PDF）\+ 数据湖/工具/Know\-How 的 RAG 检索；**长期/跨会话记忆未找到公开证据**。

### 评测、开源实测与局限

自带综合基准 **Biomni\-Eval1**：433 个实例、10 类生物推理任务，数据集在 HuggingFace（biomni/Eval1）；另在 Lab\-Bench、HLE 等外部基准评测，强调跨任务零 prompt 调优泛化；外部报道称上线后 1 万\+ 实验室使用【二手转述】。仓库 https://github\.com/snap\-stanford/Biomni ，Apache\-2\.0，2026\-09\-08 实测 3857 stars / 705 forks，最近 push 2026\-09\-07（日均级活跃），已发官方 pip 包，线上 Demo：https://biomni\.stanford\.edu 。局限：环境极重、README 自认存在已知包冲突与「many current tools are not optimized」；最佳效果仍绑定闭源前沿模型，R0\-32B 仅 Preview；执行任意代码有安全风险；Eval1 是静态题库，真实发现的新颖性/正确性最终仍靠人验证（DeepMind 称之为「验证瓶颈」）。

## 重点方案详档

### ChemCrow（罗切斯特大学，化学 agent 奠基工作）

罗切斯特大学 White Lab（Andres Bran、Andrew White、Philippe Schwaller 等），arXiv:2304\.05376，正式发表于 Machine Learning: Science and Technology 2024, 5\(2\):025005。**单 agent ReAct 循环**（基于 LangChain）\+ 任务分解与启发式 prompt；论文版含 **18 个专家设计工具**（RDKit、PubChem、合成路线、反应预测、molbloom 可购买性筛查、SMILES2Price、paper\-qa 等），证明工具增强显著降低化学幻觉。开源 https://github\.com/ur\-whitelab/chemcrow\-public （MIT，950 stars，最近 push 2024\-12\-19，低活跃），**公开版因商业 API 限制只含 12/18 工具**。仅链内上下文、无长期记忆；能力上限被工具集锁死、依赖付费 API、单线规划无反思多 agent。

### Coscientist（CMU，自主化学实验闭环，Nature 2023）

卡内基梅隆大学（Daniil Boiko、Gabe Gomes 等）\+ Emerald Cloud Lab，**Nature 624:570–578（2023\-12），DOI 10\.1038/s41586\-023\-06792\-0**。模块化多 agent：Planner（GPT\-4）、Web/Document Searcher、Code Generator/Executor（Docker 沙箱）、Automated Experiment（调用 Opentrons 液体处理机器人、Emerald Cloud Lab、Synthace）；最知名案例是数分钟自主复现钯催化交叉偶联反应条件。论文专章讨论双重用途（化武请求）拒绝与提示注入防护。开源 https://github\.com/gomesgroup/coscientist **仅含 simple\_implementation 与产物数据**（完整系统出于安全未公开，Apache\-2\.0 \+ Commons Clause，211 stars）。局限：化学限定、强依赖硬件/云实验室、闭源 LLM。

### Google AI co\-scientist（多 agent 自改进，闭源）

Google Research/DeepMind/Cloud 联合 Stanford Medicine、Imperial College 等百余家机构。白皮书 arXiv:2502\.18864（2025\-02，基于 Gemini 2\.0），正式版「Accelerating scientific discovery with Co\-Scientist」2026\-05\-19 在线于 Nature。**6 个专职子 agent**：Generation（生成假设）、Reflection（模拟诺奖级审稿人自我批评）、Ranking（锦标赛排序）、Evolution（基于批评演化）、Proximity（与证据/目标算相关性）、Meta\-Review（汇总）；以「generate–debate–evolve」用 test\-time compute 换质量。生物医学案例包括 AML 药物重定位、肝纤维化新靶点、超级细菌耐药机制（Imperial 团队十年未解问题两天提出可验证机制）。**完全不开源**，通过 Gemini for Science 与合作渠道提供；社区非官方复现（如 The\-Swarm\-Corporation/AI\-CoScientist）非 Google 官方。局限：闭源黑箱、假设仍需人工湿实验验证、评测依赖主观专家评分、官方亦承认幻觉与错误引用风险。注意与 CMU Coscientist 区分。

### CellVoyager（斯坦福，活 Notebook 单细胞探索 agent）

斯坦福 James Zou 组，bioRxiv 2025\.06\.03\.657517，2026 年春正式发表于 Nature Methods。**单 agent 在「活的」Jupyter notebook 中自主探索**：生成探索蓝图→写代码→看结果→自省纠错→继续；执行模型与假设模型可用不同 LLM；支持人在回路（每 N 步暂停）与 OpenAI DeepResearch 文献背景。工具为 Scanpy 等 Python 生信栈 \+ Streamlit GUI；默认 Claude Sonnet 4，经 LiteLLM 接任意模型。自建 CellBench 评测（只给论文背景推断实际分析，Gemini\-2\.5\-Pro 裁判），agent 比 base LLM 高最多约 23 个百分点【二手转述\+官方脚本】。开源 https://github\.com/zou\-group/CellVoyager （MIT，261 stars，最近 push 2026\-06\-02）。仅任务级记忆、无跨任务长期记忆；面向探索性分析、强依赖闭源前沿模型、多轮成本高。

### CellForge / scAgents（耶鲁等，自动「设计模型」）

耶鲁 Mark Gerstein 组联合哈佛、Helmholtz Munich 等（一作 Xiangru Tang）。ICML 2025 GenBio Workshop 论文名 scAgents；扩展版 CellForge: Agentic Design of Virtual Cell Models，arXiv:2508\.02276。多 agent 协作，**从原始单细胞数据 \+ 研究目标自动设计新模型架构并产出可训练/推理代码**（扰动预测，覆盖 scRNA\-seq/scATAC\-seq/CITE\-seq），6 个数据集上与任务专用 SOTA 竞争。开源 https://github\.com/gersteinlab/CellForge （MIT，161 stars，最近 push 2026\-09\-07，活跃）。处 workshop→预印本早期，自动设计模型的可解释性/稳定性待考。同名甄别：arXiv:2504\.04698 scAgent、CellAgent（arXiv:2407\.09811，cell\.agent4science\.cn）均为中国团队；GitHub deepmind11/scAgent 等个人项目与 Google DeepMind 无关。

### Sakana AI Scientist（日本，全自动科研流水线，参照系）

Sakana AI（东京）。v1 arXiv:2408\.06292（2024\-08）打通「想法生成 Tree\-of\-Thoughts→实验→写论文→自动审稿」，但仅支持 NanoGPT/2D Diffusion/Grokking 三个代码模板；v2 arXiv:2504\.08066（2025\-04）改用 Agentic Tree Search，生成论文通过 ICLR 2025 Workshop 同行评审；2026\-03 相关成果登 Nature 系列。开源 v1（14,509 stars）/v2（7,106 stars），自定义 LICENSE（非标准 OSI 许可）。**第三方批评（arXiv:2502\.14297 等复现）**：12 个提议实验中 5 个（42%）因代码错误失败；文献综述仅关键词匹配、把已知概念误判新颖；引用幻觉、图表重复、无误差棒/多种子重复。生物医学领域目前没有同等级全自动系统。

### 其他重要学术项目

- **BioPlanner**（FutureHouse \+ 牛津，EMNLP 2023，arXiv:2310\.10632）：本身不是自主 agent，而是「自动评测 LLM 生物实验方案规划能力」的评测框架，构建 BioProt 数据集（protocols\.io 方案转伪代码匹配评分），并演示把协议伪代码翻译为机器人指令真实执行一次湿实验；无 LICENSE、30 stars、2024\-07 后实质停更。

- **MLAgentBench**（斯坦福 SNAP，ICML 2024，arXiv:2310\.03302）：评估语言 agent 端到端做 ML 实验的基准（13 任务），系统总结长程规划失败、进度幻觉等失败模式，是 Biomni 的方法论与团队前身；2024\-06 后停更。

- **FutureHouse / Edison Scientific 生态**（美国非营利）：PaperQA2（高精度文献 RAG，多阶段取证\+逐句引用，arXiv:2409\.13740，Apache\-2\.0，9173 stars，极活跃）；Crow/FALCON/OWL 云端多步科研 agent（仅 SaaS 闭源）；Aviary（用困难科研任务训练小型开源 agent 模型，arXiv:2412\.21154）\+ ldp 框架；WikiCrow；BixBench（arXiv:2503\.00096，GPT\-4o 仅 9%、Claude 3\.5 Sonnet 仅 17%）与研究级 BixBench3（arXiv:2608\.25286，13 个前沿模型最高 0\.48 分）。

- **BioDiscoveryAgent**（斯坦福 SNAP，arXiv:2405\.17631）：planner–critic 多 agent 闭环做遗传扰动实验设计，可视作 Biomni 前序专项原型。

- **GeneAgent**（NIH/NCBI，Nature Methods 22:1677–1685, 2025\-08，arXiv:2405\.16205）：generate→self\-verify→modify→summarize 四阶段，selfVeri\-Agent 自主查询 18 个专家数据库逐条自验论断，1106 个基因集上显著降低注释幻觉，是「权威数据库自检降幻觉」代表范式。

- **SciAgents**（MIT LAMM，Advanced Materials 2024\-12，arXiv:2409\.05556）：基于微软 AutoGen 的多 agent \+ 大规模本体知识图谱图推理 \+ in\-situ learning（AutoGen teachability 把经验存入 ChromaDB——调研中少有的显式长期记忆设计），案例为生物启发材料跨学科假设发现。

- **ChatNT**（InstaDeep，已被 BioNTech 收购，Nature Machine Intelligence 2025, 7\(6\):928–941）：基于 Nucleotide Transformer 开放权重的 DNA/RNA/蛋白多模态对话 agent。

- **SpatialAgent**（Genentech，bioRxiv 2025）：自适应推理 \+ 17 个预定义「技能模板」保证空间生物学任务保真度，支持人在回路。

- **蛋白/酶设计新兴方向**：ProteinMCP（MCP 自主蛋白工程，Protein Science 2026\-03）、Agent Rosetta（arXiv:2603\.15952，把 Rosetta 封装为结构化环境，结论是「纯 prompt 工程不够、必须抽象专用环境」）、AutoProteinEngine、iBioFAB 自主酶工程平台等，论文增长快但多数无成熟开源仓库。

- **其他登记项目**：DrugAgent（多 agent 药物\-靶点预测，PMC12036430）、PerTurboAgent（迭代 Perturb\-seq 设计，PMLR 2025）、BioProAgent（神经符号约束湿实验规划，物理合规率 95\.6% vs ReAct 21%）、CRISPR\-GPT（CRISPR 全流程设计控制器）、Agentic Lab（Harvard，ObserverVision 视觉子 agent \+ AR 现场纠错）。

- **临床/医学谱系（明确边界：服务诊疗而非科研发现）**：AMIE（Google，自我对弈训练诊断问诊，Nature 2025\-04，DOI 10\.1038/s41586\-025\-08866\-7，闭源）；Med\-PaLM 2→MedLM→Med\-Gemini→MedGemma 谱系（MedGemma 2025\-05 是唯一开放权重、可本地部署者）；它们本质是医学基础模型/临床 agent，常被上层科研 agent 当推理内核。AlphaFold/AlphaGenome 是预测模型与数据库、不是自主 agent，在 agent 浪潮中作为工具节点被调用；DeepMind 未开源生物科研 agent 本体。

- **通用底座**：SWE\-agent（普林斯顿，NeurIPS 2024，20,283 stars，提出 ACI，是生信 code\-act 执行范式来源）、OpenHands（原 OpenDevin，86,860 stars，通用软件 agent 平台）、AutoGen（微软，60,873 stars，无官方生物版，SciAgents/DrugAgent 基于它）；科研向评测 ScienceAgentBench（俄亥俄州立，arXiv:2410\.05080，102 任务/44 篇论文，最佳配置也只能解出小比例）、SWE\-bench Science（复旦团队，arXiv:2608\.19799，考察单位/坐标/数值不变量的「科学契约」）。

- **BioAgent 名称核查**：系统检索后未找到以「BioAgent/BioAgents」命名、被学术圈广泛引用的标杆系统；同名者均为小型/商业/评测项目（GingerBioAgent 黑客松项目、个人项目、Elucidata Polly 商业产品、BioAgent Bench 评测集 arXiv:2601\.21800）。

## 国外方案横向对比总表

Star/Fork/最近 push 均为 2026\-09\-08 GitHub API 实测；「—」表示闭源无仓库。

|项目|出品机构|论文/出处|架构范式|主力 LLM|开源/License|Stars/活跃度|
|---|---|---|---|---|---|---|
|**Biomni**|Stanford SNAP 等|Science 2026；bioRxiv 2025|动作发现建环境 \+ 单主 agent（CodeAct/ReAct/RAG）|Claude/GPT/Gemini/本地；自研 R0\(Qwen\-32B\)|Apache\-2\.0|3,857；极活跃（2026\-09 push）|
|BioPlanner|FutureHouse/牛津|EMNLP 2023|规划能力评测框架（非 agent）|GPT\-3\.5/4|无 license|30；停更（2024\-07）|
|ChemCrow|罗切斯特大学|MLST 2024；arXiv 2304\.05376|单 agent ReAct \+ 18 工具|GPT\-4|MIT（公开版仅 12/18 工具）|950；低活跃（2024\-12）|
|MLAgentBench|Stanford|ICML 2024|ML 实验迭代 agent \+ 基准|GPT\-4 等|MIT|352；停更（2024\-06）|
|Coscientist|CMU \+ ECL|Nature 2023|多模块 agent \+ 硬件闭环|GPT\-4/Claude/Falcon|仅简化实现，Commons Clause|211；低活跃|
|Google co\-scientist|Google DeepMind 等|白皮书 2025\-02；Nature 2026\-05|6 子 agent 锦标赛演化|Gemini 2\.0|**闭源**|—；产品化推进中|
|CellVoyager|Stanford（Zou 组）|bioRxiv 2025；Nat Methods 2026|活 notebook 单 agent \+ 自省/人在回路|Claude 4/GPT\-4o/o3|MIT|261；活跃（2026\-06）|
|CellForge/scAgents|耶鲁等|ICML WS 2025；arXiv 2508\.02276|多 agent 自动设计模型|多模型|MIT|161；极活跃（2026\-09）|
|Sakana AI Scientist v1/v2|Sakana AI（日本）|arXiv 2024/2025；Nature 2026\-03|树搜索全自动科研流水线|Claude/GPT|自定义许可|14\.5k/7\.1k；2025\-12 后缓|
|AMIE|Google|Nature 2025\-04 等|自我对弈训练的诊断对话 agent|Gemini 系|**闭源**|—；研究迭代中|
|PaperQA2|FutureHouse|arXiv 2409\.13740|多阶段 RAG 文献 agent|多模型|Apache\-2\.0|9,173；极活跃|
|Aviary/ldp|FutureHouse|arXiv 2412\.21154|小 agent 模型训练环境/框架|开源小模型|Apache\-2\.0|280/137；极活跃|
|BioDiscoveryAgent|Stanford|arXiv 2405\.17631|planner\-critic 闭环|Claude|MIT|125；2025\-07|
|GeneAgent|NIH/NCBI|Nature Methods 2025\-08|生成\-自验证四阶段|GPT\-4|政府作品条款|120；2025\-12|
|SciAgents|MIT|Adv\. Mater\. 2024\-12|AutoGen 多 agent \+ 知识图谱 \+ 向量记忆|GPT\-4 等|Apache\-2\.0|639；2025\-05|
|ChatNT|InstaDeep|Nat Mach Intell 2025|多模态序列对话 agent|NT 开放权重|开源协议|917（总仓）；2026\-02|
|SpatialAgent|Genentech|bioRxiv 2025|推理 \+ 17 技能模板|GPT\-4o/Claude|MIT|207；2026\-05|
|ScienceAgentBench|俄亥俄州立|arXiv 2410\.05080|科研发现 agent 基准|多框架对比|MIT|169；2026\-07|
|BixBench\(/3\)|FutureHouse|arXiv 2503\.00096 / 2608\.25286|生信 agent 基准|多模型|Apache\-2\.0|142；2025\-10|
|SWE\-agent|普林斯顿|NeurIPS 2024|通用代码 agent（底座）|任意|MIT|20,283；极活跃|
|OpenHands|All\-Hands AI|arXiv 2407\.16741|通用软件 agent 平台|任意|MIT|86,860；极活跃|

来源：各项目 GitHub（2026\-09\-08 API 实测）、正式论文与预印本；完整 URL 见第八章。

## 横向规律与选型判断

1. **架构收敛于两条路线**：统一大环境 \+ 单主 code\-act（覆盖面与可扩展性）vs 角色化多 agent 辩论/演化（假设质量与交叉校验，但贵且慢）。

2. **工具/环境构建本身成了核心竞争力**：agent 智能上限首先取决于「动作空间」工程而非 prompt。

3. **记忆是明显短板**：没有形成跨实验、跨项目的可累积科研记忆标准方案，是差异化机会点。

4. **评测快速标准化**：静态题库→真实任务→仓库级科学契约→研究级全流程，严肃项目都应自带可复现 benchmark。

5. **开源与闭源差距客观存在但可本地化追赶**：Biomni\-R0、Aviary、MedGemma、ChatNT 证明轨迹训练专用中小模型可行，Ollama/SGLang/Custom endpoint 成标配。

6. **湿实验闭环仍处早期且门槛高**：当前最成熟的商业价值点仍是干实验——文献综合、组学分析、基因优先级、药物重定位、可计算的实验设计。

# 国内商业化平台调研

## 总体结论

1. 真正以「多智能体/Agent 编排」为产品核心并宣称落地的，集中在头部 AI4S 公司：晶泰科技、百图生科、剂泰科技、深势科技、BotaBio、水木分子、望石智慧。

2. 「智能体」在 2025–2026 成为行业统一话术，但成熟度分层明显：晶泰、华大智造 PrimeGen 属于「AI 调度真实物理实验设备」的闭环型 Agent；多数厂商处于「LLM 编排自有计算工具/知识库」的软件工作流阶段；部分本质仍是模型/工具集，仅在宣传层叠加 Agent 概念。

3. **大厂路径分化**：华为云把原「医疗智能体 EIHealth」更名为「AI 科学计算服务 AI4S」（2025\-06 更名、2025\-07 转商用），是云厂商中药物研发工具链最完整者；阿里达摩院 2026\-07 WAIC 推出「达摩灵枢」科研智能体平台（开放测试）\+ 灵枢细胞世界模型；腾讯以云深 iDrug \+ 混元医疗/分子大模型为主，Agent 靠 ADP 让客户自建；百度药物研发侧是 PaddleHelix/HelixFold 工具与 API（非 Agent），临床侧有灵医智惠/文心健康管家；字节以豆包 \+ 扣子 Coze \+ HiAgent 提供底座，自身不做垂直药物研发 Agent。

4. 临床医疗智能体（医渡、百度灵医、腾讯觅影、华大基因 GeneT）与「生物/药物分析智能体」是两条赛道，本报告均收录但分别标注。

5. 测序/组学方向出现明确 Agent 产品：华大智造 PrimeGen（干湿协同多智能体，登 Nature Biomedical Engineering）、华大基因 GeneT Agent，是组学侧最硬的两个落地证据。

6. 候选对象全部真实存在且当前在营，无「查无此司」；但未知君、星亢原、燧坤的「平台」是内部研发能力，**没有对外可注册的 Agent 产品**。

7. 大量「全球首个/唯一产业化 Agent」表述出自公司自身或财经二次转述，属【厂商宣称】；上市公司年报/公告可信度高于融资公关稿。

8. 通用 Agent 平台（扣子、腾讯云 ADP、阿里百炼、文心智能体）上有大量生物医学应用，但多为医院/高校/第三方自建案例，非平台官方生物产品。

## AI 制药 / AI4S 公司详档

### 百图生科 BioMap：BioMap OS / xTrimo / 发现助手

生命科学基础大模型公司，核心为 xTrimo 大模型家族 \+ BioMap OS 生命科学发现系统，覆盖靶点发现、蛋白功能/性质预测、AIGP（AI 生成蛋白）、跨模态推理。**已查证**：官网产品在营，xTrimo 与 BioMap OS 存在，2025\-04 发布「生成式发现系统」、核心为「发现助手」，发布会材料明确写「以多智能体系统重构技术底层……智能体智能调用自研核心工具和外部资源……自然语言对话重构科研交互」。**厂商宣称**：xTrimo V4 参数 2680 亿、MoE、覆盖 7 大生命模态、300\+ 任务 SOTA、「全球首个/最大」。架构为「基础大模型 \+ 多智能体编排 \+ 自研工具/外部资源 \+ 干湿闭环」，模型全自研。在营，以合作/共创为主（2026\-06 与和铂医药共建 MegaStream TechBio），早期商业牵引为公司口径。局限：平台不公开注册、外部难独立验证其 Agent 自主性与效果，透明度低。来源：https://www\.biomap\.com/product ；https://www\.biomap\.com/company 。

### 晶泰科技 XtalPi（2228\.HK）：Genius Agents 矩阵 \+ 机器人湿实验闭环

量子物理 \+ AI \+ 机器人湿实验的港股上市平台公司，**证据等级高**：2025 年报明确写「intelligent multi\-agent orchestration」、200\+ 模型覆盖全流程（https://ir\.xtalpi\.com/media/l52bqs0b/2025\-annual\-report\_c\.pdf ）。以 Agentic AI 为智能中枢、领域科学模型做预测设计、机器人做物理验证的「自主科学发现平台 XtalPi Science」；抗体平台 XtalFold（2025 新增 Ultra 模式，入选 WAIC 十大创新技术）。具名 agent 产品包括 **Agentic Genius、X\-Buddy、PatSight、MolAgent、Vast Agent 虚拟化合物库、合成机器人与机器人编排平台**；公司称 AI agents 每周自主编排上万次化合物合成实验【厂商宣称/财经转述】。架构为「AI 预测（专家脑）→ Multi\-Agent 拆解调度模型与机器人 → 机器人湿实验 → 数据回流」闭环。已商业化并有平台授权（2025\-12 与甘李药业 AI 多肽平台合作），2026\-03 报道首次年度盈利。**是国内证据最充分的「Agent 调度物理实验」案例之一**；局限是主要服务自有/合作闭环与 to\-B 授权、非开放公测、自主程度外部难复核、重资产。官网 https://www\.xtalpi\.com/ 。

### 剂泰科技 METiS（港股 2026 上市，「AI 药物递送第一股」）

独立公司（陈红敏、赖才达、王文首 2020 年创立，早期与晶泰系有渊源但已独立融资上市，2026\-05 挂牌），不是 XtalPi 内部部门。NanoForge 平台 = AI 纳米基座大模型 \+ 千万级 LNP 脂质库 \+ 量子化学/分子动力学 \+ 高通量干湿闭环，方案含 AiLNP、AiRNA、AiTEM。**明确具名智能体 ALAN**：业内首个「纳米递送人工智能体」，作为 NanoForge 智能接口接受自然语言/结构化查询，理解分解任务、动态激活基础模型与数据集（精选脂质库、内部筛选数据、专利文献）、多模型输出集成（来源含北京市科委官网转载，较中立）；招股材料另提 METiS 智能体；CEO 谈 AI Agent 调度全平台。模型自研；已上市，AiTEM 2026\-08 落地恒瑞医药本地化部署，自有管线 MTS\-004 达 III 期主要终点、MTS\-105 获 FDA 孤儿药资格【厂商宣称】。「全球首个」、库规模（\>1000 万脂质、约 10 万实验数据点）为一方口径；聆讯稿披露 2024–2025 累计亏损较大，ALAN 为内部接口不开放试用。来源：https://www\.metistechbio\.com/about\.html ；https://kw\.beijing\.gov\.cn/xwdt/kcyx/xwdtkjqy/202509/t20250918\_4204758\.html 。

### 深势科技 DP Technology：Hermite / 玻尔 Bohrium / SciMaster / 玻尔·科学空间

2018 年成立的 AI for Science 公司，基座为「深势·宇知科学发现智能引擎」，2025\-12 完成 C 轮（约 8 亿元，媒体口径）。产品矩阵：**Hermite®** 药物计算（CADD）平台（结构预测、对接、虚拟筛选、Uni\-FEP、先导优化）；**玻尔 Bohrium** 科研空间站（「科研界 Hugging Face」，文献/算力/算法，称 1\.7 亿学术文献、300 万科学家，均为公司口径）；**SciMaster**（2025\-07\-26 与上海交大、上海算法创新院联合发布，依托科学基座大模型 Innovator 的通用科研智能体，贯通读\-算\-做，入口 https://scimaster\.bohrium\.com/ ）；**玻尔·科学空间**（2026\-08 公测，内置 BioMaster、PharmMaster、MatMaster 等学科专家智能体）。Agent 分层清晰：SciMaster/科学空间是明确 Agent；Hermite 原为 CADD 工具集，其招聘 JD 明确「基于 Hermite 构建 AI Agent 工作流」，Agent 化升级进行中。局限：通用科研 Agent 与垂直药物 Agent 是两套产品，药物侧 Agent 化尚在升级，科学计算结果仍强依赖专家校验。

### 英矽智能 Insilico Medicine（03696\.HK）：Pharma\.AI

2014 年创立、2025 港股上市，端到端生成式药物发现引擎，四大模块 Biology42（含 PandaOmics）、Chemistry42、Medicine42、Science42，2025 年上线 Nach01、MDFlow、MolSpace，提出「制药超级智能」愿景，Science MMAI Gym 把通用基础模型训练成药物发现 agent。**Agent 形态：部分是/演进中**——Pharma\.AI 本质是平台 \+ 多模块软件，2025–2026 新增 agentic workflows 与自动化实验室 OpenClaw（「龙虾」）智能体调度机器人实验。已上市，年报称服务全球前 20 大药企中的 13 家、软件收入同比 \+23\.8%、20\+ 临床/IND 资产【业绩口径】。局限：传统模块更接近专业软件套件而非对话式自主 Agent，核心仍靠自有管线验证。

### 望石智慧 StoneWise：MolVortex / MolVado 医药早研智能体

2018 年成立的小分子 AI 药物设计公司，2026\-03 与北大共建「智慧药物研发北京市重点实验室」。MolVortex 被定义为「以药物化学思维链（CoT）为基础的小分子药物智能设计研发平台/医药早研智能体」，自然语言拆解任务、调用子工具做分子设计评估、人循环交互、落到湿实验闭环；自研多模态 3D 分子大模型。自称服务 100\+ 家机构（武田、拜耳、辉瑞等，公司/媒体口径），自研 HPK1 抑制剂获中美临床批件并完成 I 期首例给药，2026\-05 与广药、华为签生态合作。**风险提示**：企查查显示 2024 年参保约 14 人，与「服务 100\+」叙事存在体量反差；Agent 效果缺第三方独立评测，客户与管线多为自述。

### 水木分子 Pharmolix（清华 AIR 孵化）：ChatDD / OpenBioMed Skills

2023 年清华智能产业研究院 AIR 孵化（聂再清任首席科学家）。ChatDD 对话式药研助手覆盖立项、靶点、分子设计、临床试验设计、药物重定位；商业版 ChatDDFM®；开源多模态 BioMedGPT / BioMedGPT\-R1（2025\-02 基于 DeepSeek\-R1 升级，开源可商用）；产品「水木知了」。**Agent 战略最显性之一**：2025 年提出「全球首个生物医药智能体战略」，三层架构（知识基础层 / Agent 引擎层 / 行业与私有任务智能体层）；2026\-04 与清华 AIR 发布 **OpenBioMed Skills**——把专家决策流程编码为可执行 Agent Skill，首批 45 项专业技能，可经飞书/钉钉/微信远程指挥。模型走自研 ChatDDFM \+ 开源双轨。局限：初创、商业化规模有限，Skill 端到端「干活」仍偏演示/早期。

### BotaBio（恩和生物）：SAION AI；衍进科技辨析

用户所写「BotaBio/衍进科技」实为两家公司。**Bota Bio（恩和生物）**2026\-03 发布 SAION AI，号称「首个面向生物制造的 Physical AI 平台」，**三层架构**：Cognition（基因\-蛋白\-细胞\-发酵多尺度认知，数据来自 Cell2Cloud 生物铸造厂）/ Orchestration（Agent harness 编排引擎，LLM 驱动多智能体协作、工具调用、端到端科研流，宣称集成 316 个专业科学工具）/ Execution（闭环实验执行）；明确 multi\-agent \+ tool invocation \+ 工作流编排 \+ 物理执行闭环。发布时间短、独立验证少，「全球首个」「316 工具」为【厂商宣称】。**杭州衍进科技**（晁然创立）做智能柔性生物铸造系统「达尔文」，在生物 CAD 平台输入设计后自主完成 DNA 拼接、基因编辑到下游验证，属自动化生物铸造厂，**未见 LLM 多智能体对外宣传、无公开注册 Agent 产品**，判定为「自动化平台（弱 Agent/无 LLM 证据）」。

### 非 Agent / 证据不足对象（如实标注，避免拔高）

- **星亢原 NeoX**：AI \+ 计算生物物理 \+ 高通量实验攻「不可成药」PPI 靶点，MetaPPI™ 平台；**未找到 Agent 证据**，是「数据\-机理\-算法」计算研发平台/模型工具集，不对外卖 Agent；2026\-08 完成约 1 亿美元融资（媒体口径）。

- **燧坤智能 Silexon AI（南京）**：2018 年图灵人工智能研究院孵化，做靶点发掘、药物重定位、MHC 表位预测等；在业但最近一轮公开融资停留在 2021\-09，**未找到 2024 年后 Agent/大模型新产品公开证据**，属传统 AI 模型/工具服务商。

- **未知君 XBiome（深圳）**：肠道微生态 AI 制药公司，底层生信平台 \+ AI 平台 \+ 自动化高通量湿实验，4 条管线进临床、2 条到 II 期【公司口径】；**未找到 LLM/多智能体证据**，「AI 平台」是微生物组分析/菌株筛选模型，无对外 Agent 产品。

## 科技大厂路径分析

### 华为云：AI 科学计算服务（原 EIHealth）\+ 盘古药物分子大模型

官网明确公告：**2025\-06 原「医疗智能体（EIHealth）」更名为「AI 科学计算服务（AI4S Service）」**，控制台由盘古辅助制药平台 \+ 基因平台合并，2025\-07 由公测转商用（https://www\.huaweicloud\.com/product/eihealth ）。面向基因组、药物研发的云端 AI 研发平台，含小分子设计（对接、苗头化合物、口袋设计）、基因分析流程，底层盘古药物分子大模型（与中科院上海药物所合作，学习 17 亿药物分子结构，公司口径）与 SPONGE。**名义叫「智能体」，实质是「AI 工具/流程平台 \+ 大模型」，不是自主规划型对话 Agent**；已商用计费，生态方基于盘古做垂直智能体。局限：工具属性强于自主智能体，药物研发 know\-how 依赖合作伙伴。

### 百度：药物研发线与临床线必须分开看

（a）**药物研发/生物计算线**：PaddleHelix 螺旋桨 \+ HelixFold（开源工具集/模型 \+ 智能云 CHPC 付费 API；HelixFold3 2025\-01 对标 AlphaFold3，HelixFold\-S1 推理大模型 2025\-07，HelixDesign\-Binder 论文 arXiv:2505\.21873）——是模型/工具集与自动化 pipeline，**非 Agent**。（b）**临床/健康线**：灵医智惠（面向医疗机构 CDSS、病案质控、科研平台）\+ 文心健康管家（2025\-12\-17 升级，依托「猎户座 Multi\-agent 人机协同系统」做轻症咨询、复杂病规划、健康管理）——是 C 端/临床方向 Multi\-agent，不做生物分子分析。结论：百度没有面向药物研发/生物分子分析的对外 Agent。

### 阿里巴巴：达摩灵枢科研智能体 \+ 灵枢细胞世界模型

**达摩灵枢 DAMO Lingshu**：2026\-07 WAIC 推出并对外开放测试，「专通融合」（通用大模型 \+ 专业模型/工具）范式的科研智能体平台，目前未商用。**灵枢细胞 Lingshu\-Cell**：2026\-04 发布的生成式细胞世界模型（掩蔽离散扩散，全转录组尺度预测基因扰动/药物响应，虚拟细胞挑战赛 H1 基准最佳平均排名，有论文/预印本证据，较硬），它本身是被 Agent 调用的专业世界模型。阿里云侧以通义/Qwen、百炼提供医疗 MaaS 与 Agent 搭建底座（医朵云临床研究助手基于 Qwen3/Qwen\-VL，称单例入排成本降 70%\+，为合作方口径）。局限：科研 Agent 刚公测，偏研究而非药企生产工具，产业闭环尚早。

### 腾讯：云深 iDrug \+ 觅影 \+ 混元 \+ ADP

**云深 iDrug**（原云深智药，2020 上线）：临床前 AI 新药发现平台，tFold 结构预测、70\+ ADMET 性质、Billion 级虚拟筛选——本体是 AIDD 工具/平台、非对话式自主 Agent；腾讯觅影是医疗影像 AI（临床方向，500\+ 机构、辅助近 1000 万人次检查为公司口径）；混元下设医疗/分子/基因大模型；**真正的 Agent 在腾讯云智能体开发平台 ADP**（供药企自建文献检索、病历结构化、合规校验等 Skill）与微信直连健康智能体。药物研发侧没有对外自主 Agent，强在算法模块与生态投资（投了晶泰、英矽、深势等）。

### 字节跳动：底座 \+ 生态，无自研垂直药物研发 Agent

豆包大模型（1\.8 强化多模态 Agent/工具调用）\+ 火山引擎 HiAgent 企业智能体平台 \+ 扣子 Coze 搭建工具构成 Agent 底座；C 端有 2025\-07\-08 上线的「小荷 AI 医生」独立 App（健康咨询、报告解读，非药物研发）；行业案例为礼来 HCP Chatbot、美中爱瑞肿瘤医院接入豆包 \+ HiAgent。字节自身不做生物分子/药物研发垂直 Agent，缺乏自研生命科学专业模型与湿实验闭环，生物分析能力取决于生态伙伴。

## 医疗数据 / 测序组学智能体

### 医渡科技 Yidu Tech（02158\.HK）：临床医疗智能体（非药物研发）

核心 YiduCore「AI 医疗大脑」（2025\-02 接入 DeepSeek）；「1\+N\+X」医生 Copilot 矩阵（1 个 AI 中台 \+ N 个大模型 \+ X 场景），含 Dr\.Copilot 临床助手、医渡智循、「灵析智管」运营智能体；AI 中台支持医院自建智能体。模型走自研垂域 \+ 纳管 DeepSeek 等开源。上市、规模落地（AI 中台/Copilot 落地 50\+ 三甲为公司口径）。赛道是临床医疗/医院信息化，不做分子级生物分析。

### 华大智造 MGI（688114\.SH）：PrimeGen 干湿协同多智能体

**证据等级高（上市公司公告 \+ Nature 子刊论文）**。PrimeGen 以 LLM 为「中枢大脑」，协调**搜索、引物设计、协议脚本生成、实验执行与质控四类智能体闭环协作**，配合 ATOPlex 平台（最多 955 扩增子），上交所公告称其为「全球首个以 LLM 为核心的靶向测序全流程 AI 智能体」并登 Nature Biomedical Engineering；另有 αLab Studio 智能实验室管理平台（数字孪生、智能排产、原子级设备控制）与「智库云枢」样本价值转化平台。模型融合 DeepSeek\-R1、Evo2 等开源/外部大模型 \+ 自研工具。**是「LLM 多智能体调度真实测序实验」的硬闭环、组学侧最扎实案例**；局限是绑定自有测序/自动化硬件、聚焦靶向测序场景、通用性有限。来源：https://www\.mgi\-tech\.com/mgi\-news/1090\.html ；https://static\.sse\.com\.cn/disclosure/listedinfo/announcement/c/new/2026\-04\-25/688114\_20260425\_S4F8\.pdf 。

### 华大基因 BGI（300676\.SZ）：GeneT Agent

基因检测多模态大模型 GeneT（2024\-09 首发）→ 2025\-09\-09 发布 SEQALL、**GeneT Agent**、iGeneT Pro；GeneT Agent 可自主执行临床问诊、生信分析、质控验证、证据查询、引物设计、报告生成、遗传咨询全链条，是明确多步自主执行的基因检测通用智能体；已在 241 家机构应用（遗传病诊断，公司/媒体口径）。聚焦临床基因检测/遗传咨询而非新药研发。

## 通用 Agent 平台上的生态案例（非平台官方生物产品）

定性：以下为第三方基于通用底座自建的生物医学智能体，证明生态活跃度，但不是扣子/百炼/ADP 官方出品：①扣子 Coze × 中康科技「医疗专家 Skill」（2026\-06）；②基于 Coze 的学术研究级智能体（尘肺病诊疗沟通智能体登《新医学》、循证护理问答、单细胞肿瘤耐药 CellResDB\-Robot 有 PMC 论文、精神科护理伦理智能体）；③阿里云通义/百炼 × 医朵云「临床研究助手」（2025\-10）；④腾讯云 ADP 药企知识中台/合规 Agent（约 11 个标准 Skill）。生态小结：已从「问答/RAG 知识库」进阶到「专业 Skill \+ 多模型协作 \+ 工作流执行」，但涉及分子设计、组学分析、药物研发的深度案例仍少，主流是临床、护理、文献、项目管理与医药商业场景，专业准确性与数据合规是共性瓶颈；文心智能体平台未找到具行业影响力的官方/头部「生物/药物分析」标杆，证据不足。

## 国内平台横向对比速查表

|主体|核心平台/Agent|Agent 形态判定|模型路线|商业化（2026\-09）|赛道|
|---|---|---|---|---|---|
|百图生科|BioMap OS/发现助手|是（多智能体，公司发布）|全自研 xTrimo|在营，合作/共创|蛋白/药物发现|
|晶泰科技|Genius Agents/MolAgent 等|是（调度机器人，年报背书）|自研领域模型|上市、已商用|药物发现\+自动化|
|剂泰科技|NanoForge/ALAN、METiS|是（具名递送智能体）|自研|2026 港股上市|药物递送/制剂|
|深势科技|SciMaster、科学空间、Hermite|是（通用\+学科；Hermite 升级中）|自研宇知/Innovator|在营，C 轮|通用科研\+CADD|
|英矽智能|Pharma\.AI（42 系列）\+OpenClaw|部分是（平台为主，Agent 演进）|自研\+训练开源|上市、已商用|端到端药物发现|
|望石智慧|MolVortex/MolVado|是（早研智能体）|自研多模态分子模型|在营，小体量|小分子早研|
|水木分子|ChatDD/OpenBioMed Skills|是（Agent 战略\+45 Skills）|自研\+开源\(DeepSeek\)|在营，初创|药研助手/大模型|
|Bota Bio|SAION AI|是（三层 Physical AI，316 工具）|LLM\+AI4S 模型|2026\-03 新发布|生物制造|
|衍进科技|达尔文生物铸造厂|弱/自动化平台，无 LLM Agent 证据|自研\+ML|在营|合成生物制造|
|星亢原|neoPlatform/MetaPPI|否（计算平台/模型）|自研|在营、融资|AI 药企|
|燧坤智能|靶点调研工具等|未找到 Agent 证据|自研|在业但低调（A 轮后）|AI\+制药|
|未知君|AI 微生物组平台|否（生信分析平台）|自研|在营|微生态药物|
|华为云|AI4S（原 EIHealth）\+盘古药物|工具/流程平台（名「智能体」实弱 Agent）|自研盘古|2025\-07 商用|云·药物/基因|
|百度|PaddleHelix/HelixFold；灵医/文心健康管家|药物侧否（工具 API）；临床侧是（Multi\-agent）|自研文心/飞桨|开源\+API；C 端在营|生物计算\+临床健康|
|阿里|达摩灵枢、灵枢细胞；通义/百炼|达摩灵枢是（公测）；细胞是世界模型|自研通义\+灵枢|平台公测；云商用|虚拟细胞/科研|
|腾讯|云深 iDrug；觅影；ADP|iDrug 工具；Agent 靠 ADP 自建|自研混元/tFold|在营 to\-B|AIDD\+临床\+底座|
|字节|豆包/HiAgent/扣子；小荷 AI 医生|底座是；无自研药研 Agent|自研豆包|大规模商用|底座\+C 端健康|
|医渡科技|YiduCore/AI 中台/Dr\.Copilot|是（临床方向）|自研\+接入 DeepSeek|上市、规模落地|临床医疗/科研|
|华大智造|PrimeGen 多智能体/αLab|是（调度测序实验，论文背书）|LLM（融合开源）\+自研|上市、商用|测序/实验室自动化|
|华大基因|GeneT Agent/iGeneT Pro|是（基因检测全链）|自研 GeneT|在营、机构落地|临床基因检测|

来源：各公司官网、上市公司年报/公告（港交所/上交所）、权威媒体与论文；状态基准 2026\-09\-08。

## 关键判断：「真 Agent」三档与核验标准

- **第一档（Agent 调度物理实验、有论文/年报硬证据）**：晶泰 Multi\-Agent、华大智造 PrimeGen、Bota SAION（新）、英矽 OpenClaw（早期）。

- **第二档（LLM 编排自有计算工具/知识库的软件 Agent，已发布产品）**：百图发现助手、剂泰 ALAN、深势 SciMaster/科学空间、水木 ChatDD\+Skills、望石 MolVortex、阿里达摩灵枢、医渡 Dr\.Copilot、华大基因 GeneT Agent、百度文心健康管家（临床）。

- **第三档（名为智能体实为工具/流程，或仅内部能力）**：华为云 AI4S、腾讯 iDrug、百度 HelixFold、星亢原/未知君/燧坤/衍进。

模型路线分野：头部专业公司坚持自研生命科学基座；临床/平台型走「自研垂域 \+ 纳管 DeepSeek/Qwen 开源」；大厂走通用大模型 \+ 专业模型「专通融合」。**开放可得性普遍偏低**（除 HelixFold API、BioMedGPT 开源、深势可注册、达摩灵枢公测外，多数只能 BD/合作/私有化接触），这是行业最大的「可验证性」风险。核验「全球首个/唯一/超级智能」话术应回到三类硬证据：①同行评议论文；②上市公司年报/公告；③可复现的公开产品/开源。药物研发/生物分子分析 Agent 与临床诊疗/基因检测 Agent 是两类需求，采购对标不可混为一谈。

# 前沿论文综述（2024–2026，69 篇）

## 综述方法与总体分布

检索源为 arXiv API（标题/摘要/ID 三级核验）、Crossref（卷期作者核验）与出版方页面；以 2024–2026 年为主，保留 9 篇 2023 年奠基性工作。**每篇论文的 arXiv ID/DOI/URL 均经独立核验（标题\-作者\-日期一致），未使用任何无法核验的文献**。年份分布：2023 年 9 篇、2024 年 19 篇、2025 年 26 篇、2026 年 15 篇（截至 2026\-09\-08）；venue 分布：Nature/Nature Microbiology/Science 4 篇，NeurIPS/ICLR/ACL 收录 7 篇，其余为经核验的 arXiv 预印本（部分在投/已被接收，以原文页面为准；预印本未经同行评审，结论强度低于正刊顶会）。下表按 12 个主题呈现关键信息（标题、作者/机构、年份/venue、ID、核心贡献）。

## 主题一：Scientific Agent 架构综述与新范式（P01–P05）

|编号|标题 / 作者机构|年份/venue|ID|核心贡献|
|---|---|---|---|---|
|P01|The Rise and Potential of LLM Based Agents: A Survey／复旦 NLP 等|2023，arXiv（高引奠基综述）|2309\.07864|提出「Brain–Perception–Action」架构与单体\-多体\-人机协作演进路线，是领域 agent 的通用架构坐标系|
|P02|Agentic AI for Scientific Discovery：A Survey／多机构产业研究团队|2025\-03，arXiv|2503\.08979|梳理自主度谱系（辅助→半自动→全自动闭环），把科学方法回路映射为 agent 模块|
|P03|A Survey of LLM\-based Agents in Medicine: How Far from Baymax?／Wenxuan Wang 等|2025\-02，ACL 2025|2502\.11211|提出医学 agent 四层架构（Profile/临床规划/医学推理/外部能力增强）|
|P04|LLM4Cell：LLM 与 agentic 模型单细胞生物学综述／Dip 等|2025\-10，arXiv|2510\.07793|区分「会聊天的模型」与「能执行分析流程的 agent」，壁垒在分析流程正确编排|
|P05|Biomni（Science 版：Autonomous biomedical research with an AI agent）／Huang、Leskovec 等，Stanford SNAP|2026，Science 393|10\.1126/science\.adz4351|action discovery 自动构建统一行动空间 \+ CodeAct 通用科研 agent；数据湖接地压制事实幻觉|

## 主题二：多智能体协作在生物/科研场景（P06–P09）

|编号|标题 / 作者机构|年份/venue|ID|核心贡献|
|---|---|---|---|---|
|P06|AgentVerse／清华/OpenBMB|2023\-08，arXiv|2308\.10848|「招募→协作→动态调整」通用多 agent 流程，专家角色分工\+协调者范式源头|
|P07|SciAgents／Ghafarollahi、Buehler，MIT|2024\-09，Adv\. Mater\. 2024\-12|2409\.05556|多 agent 在本体知识图谱上做本体论/涌现/非局部三类关系图推理生成跨学科假设|
|P08|BioAgents／Mehandru 等，UC Berkeley \+ Genentech|2025\-01，arXiv|2501\.06314|面向湿实验生物学家的多 agent 生信分析，强调需求澄清与结构化交接物而非自由对话|
|P09|AutoScientists／Gao、Fang、Zitnik，哈佛医学院|2026\-05，arXiv|2605\.28655|可自组织、数天至数周长运行的「科学家 agent 团队」，团队结构随阶段自动重组、状态持久化|

## 主题三：Tool Use / RAG for Biology（P10–P14）

|编号|标题 / 作者机构|年份/venue|ID|核心贡献|
|---|---|---|---|---|
|P10|ChemCrow／Bran、White、Schwaller 等，EPFL\+罗切斯特|2023\-04；Nat Mach Intell 2024|2304\.05376|18 个专家化学工具 \+ ReAct，证明工具增强显著缓解领域幻觉|
|P11|BioCoder／Tang、Gerstein 等，耶鲁|2023\-08，NeurIPS 2023 D\&B|2308\.16458|2269 个生信代码生成任务，界定 agent「代码执行手」能力下限|
|P12|GeneAgent／Wang、Lu 等，NIH/NLM/NCBI|2024\-05；Nat Methods 2025\-08|2405\.16205|plan\-and\-execute \+ 自验证，自主查多个权威库并逐条自校验，降低基因集注释编造|
|P13|PaperQA2（Language Agents Achieve Superhuman Synthesis）／FutureHouse|2024\-09，arXiv|2409\.13740|检索→分块精读→候选答案辩论→逐句带引用生成，跨文献综述超领域专家、零幻觉引用|
|P14|OpenScholar／Asai 等，AI2 \+ 华盛顿大学|2024\-11，arXiv|2411\.14199|4500 万论文专用检索索引 \+ 自反馈检索管线，通用网页搜索不适合科研|

## 主题四：Agentic 科学发现闭环（P15–P20）

|编号|标题 / 作者机构|年份/venue|ID|核心贡献|
|---|---|---|---|---|
|P15|The AI Scientist／Lu、Clune、Ha 等，Sakana AI|2024\-08，arXiv|2408\.06292|首次打通想法→代码→实验→出图→论文→自动审稿的端到端全自动闭环|
|P16|The AI Scientist\-v2／Sakana AI 等|2025\-04，arXiv|2504\.08066|Agentic Tree Search 替代线性流水线、摆脱代码模板，达 workshop 论文水平；方案空间可回溯|
|P17|Accelerating Scientific Discovery with Co\-Scientist／Gottweis、Weng、Tu 等，Google DeepMind|2025\-02，arXiv（Nature 2026\-05）|2502\.18864|超级协调 agent \+ 专精 agent，锦标赛式进化迭代假设，设元反思 agent|
|P18|ResearchAgent／Baek 等，KAIST \+ 微软研究院|2024\-04，ICLR 2024|2404\.07738|迭代读文献生成想法并基于证据与自反馈多轮修订，提升新颖性与可行性|
|P19|Agent Laboratory／Schmidgall 等，JHU 等|2025\-01，arXiv|2501\.04227|按科研阶段分相、专职 agent 协作，每相产出可审查中间物的轻量闭环|
|P20|PiFlow／Pu、Lin、Chen，西湖大学等|2025\-05，arXiv|2505\.15047|把发现形式化为科学原理引导的结构化不确定性消减，以原理约束过滤假设|

## 主题五：单细胞/基因组/转录组分析 Agent（P21–P26）

|编号|标题 / 作者机构|年份/venue|ID|核心贡献|
|---|---|---|---|---|
|P21|CellAgent／Xiao 等，天津大学等|2024\-07，arXiv（中国团队）|2407\.09811|规划\+多分析步骤\+审查 agent 自动跑通 scRNA\-seq 全流程的早期模板|
|P22|GenoMAS／Liu、Wang 等，UIUC|2025\-07，arXiv|2507\.21035|代码驱动多 agent 自由写\-跑\-错\-改做基因表达分析，保留 notebook 级可复现轨迹|
|P23|K\-Dense Analyst／K\-Dense AI 等|2025\-08，arXiv|2508\.07043|规划\-验证双环（外环规划、内环执行验证）层级多 agent，阻断错误传播|
|P24|CellTypeAgent／Chen、Li 等，UNC|2025\-05，arXiv|2505\.08844|以证据/不确定性/可解释为核心的可信细胞类型注释「窄而深」专项 agent|
|P25|HypoGeneAgent／Yuan 等，Genentech|2025\-09，arXiv|2509\.09740|假设 agent 介入 Perturb\-seq 聚类分辨率选择等依赖经验的决策点|
|P26|Benchmarking LLM\-based Agents for Single\-cell Omics／Liu 等|2025\-08，arXiv|2508\.13201|按完整任务链评测并对错误归因（规划错/工具错/生物学错）|

## 主题六：蛋白质/设计/药物发现 Agent（P27–P32）

|编号|标题 / 作者机构|年份/venue|ID|核心贡献|
|---|---|---|---|---|
|P27|DrugAgent／Liu 等，USC/CMU/Stanford|2024\-11，arXiv|2411\.15692|多 agent 编排 ADMET、DTI、分子优化等 ML 工具链，人类保留关键决策门|
|P28|DrugPilot／Li 等|2025\-05，arXiv|2505\.13940|参数化推理 agent，决策路径可保存/审计/再执行，破解工具孤岛|
|P29|RAG\-Enhanced Collaborative LLM Agents for Drug Discovery／Lee 等，KAIST\+Genentech|2025\-02，arXiv|2502\.17506|多 agent 共享带版本领域知识库（团队级 RAG 记忆），减少重复劳动与事实分歧|
|P30|LLM Agent Swarm for Hypothesis\-Driven Drug Discovery／Song、Chen 等|2025\-04，arXiv|2504\.17967|大规模 agent 蜂群并行产生/筛选假设，以多样性保持避免过早收敛|
|P31|Protein Design with Agent Rosetta／Teneggi 等，Polymathic AI \+ Flatiron|2026\-03，arXiv|2603\.15952|为 Rosetta 定制结构化环境与 DSL，结论：专业 agent = LLM \+ 领域 DSL \+ 受约束环境|
|P32|ChatDRex／Süwer、List、Baumbach 等，TUM/汉堡大学|2025\-11，arXiv|2511\.21438|对话式无代码多 agent 做疾病模块识别与药物重定位，面向不会编程的研究者|

## 主题七：Self\-reflection / Self\-improvement / Self\-evolving（P33–P37）

|编号|标题 / 作者机构|年份/venue|ID|核心贡献|
|---|---|---|---|---|
|P33|Reflexion／Shinn、Yao 等，普林斯顿/东北大学|2023\-03，NeurIPS 2023|2303\.11366|自然语言自我反思作为口头强化，失败教训写入情景记忆下次改进，无需梯度|
|P34|Self\-Refine／Madaan 等，CMU/AI2|2023\-03，NeurIPS 2023|2303\.17651|同模型交替产出者/评审者自迭代，输出前自检内循环（需设停止条件）|
|P35|EvoAgent／Yuan 等，复旦 \+ 微软亚研|2024\-06，arXiv|2406\.14228|进化算法自动生成/优化多 agent 团队本身（角色、提示、协作结构）|
|P36|A Survey of Self\-Evolving Agents／Gao、Hua 等，清华/俄亥俄州立|2025\-07，arXiv|2507\.21046|自进化统一分类法（进化什么/何时/如何/在哪），优先参数不变的外部可回滚进化|
|P37|SpaCellAgent／Wang 等|2026\-07，arXiv|2607\.07467|自进化多 agent 落空间单细胞轨迹分析，进化须绑定明确任务反馈且可被人审查|

## 主题八：Agent 评测基准（P38–P46）

|编号|标题 / 作者机构|年份/venue|ID|核心贡献|
|---|---|---|---|---|
|P38|ScienceAgentBench／Chen 等，OSU|2024\-10，ICLR 2025|2410\.05080|102 真实数据驱动发现任务/44 篇论文/9 位专家质控，还原真实研究工作流|
|P39|MLE\-bench／Chan 等，OpenAI|2024\-10，arXiv|2410\.07095|真实 Kaggle 工程任务评测，要求可提交、有客观 ground\-truth 分数|
|P40|LAB\-Bench / LABBench2／Laurent、Rodriques 等，FutureHouse|2024\-07 / 2026\-02|2407\.10362 / 2604\.09554|2400\+ 题覆盖生物研究刚需能力；二代从「考知识」转向「考完成真实工作」|
|P41|BixBench／Mitchener 等，FutureHouse\+ScienceMachine|2025\-03，arXiv|2503\.00096|60\+ 真实分析场景/200\+ 开放问题，过程性评测、中间步骤可回放|
|P42|DiscoveryBench／Majumder 等，AI2 等|2024\-07，arXiv|2407\.01725|基于「已知答案真实数据集」的回放式发现基准|
|P43|RE\-Bench／Wijk、Lin 等，METR|2024\-11，arXiv|2411\.15114|以人类专家为标尺按任务难度/耗时标定，自主度是连续谱而非布尔值|
|P44|MedAgentBench／Jiang、Zou、Ng 等，Stanford|2025\-01，arXiv|2501\.14654|逼真虚拟 EHR 交互环境评测临床 agent，高风险领域须内建操作审计|
|P45|HeurekaBench／Panigrahi、Brbić 等，EPFL|2026\-01，arXiv|2601\.01678|专评 co\-scientist 假设质量：新颖性×可行性×可证伪性×证据多维评分|
|P46|Science Sandboxes／Rao（哈佛）、Singh（CZI）等|2026\-08，arXiv|2608\.30165|「科学沙盒」环境化评测：在隔离可复现真实科研环境观察完整科学行为，未来竞争在环境工程|

## 主题九：GUI/实验设备控制与实验室自动化（P47–P52）

|编号|标题 / 作者机构|年份/venue|ID|核心贡献|
|---|---|---|---|---|
|P47|Coscientist／Boiko、Gomes 等，CMU|2023\-12，Nature 624|10\.1038/s41586\-023\-06792\-0|GPT\-4 经机器人 API 真实执行化学合成；物理实验须动作白名单、急停、双人放行|
|P48|A\-Lab／Szymanski、Ceder 等，LBNL/UC Berkeley|2023\-11，Nature 624|10\.1038/s41586\-023\-06734\-w|17 天自主合成 41 种新材料，主动学习闭环 \+ 自动化硬件；须管理异步反馈与实验队列|
|P49|BacterAI／Dama、Jensen 等，密歇根大学|2024，Nat Microbiol 8|10\.1038/s41564\-023\-01376\-0|自主提出下一实验→真实培养→回流，以信息增益最大化用最少实验映射细菌代谢|
|P50|CRISPR\-GPT／Qu、Huang 等，普林斯顿/普渡|2024\-04，arXiv|2404\.18021|CRISPR 全流程（向导选择/协议生成/结果分析）方法 agent，成熟 SOP 可封装为方法 agent|
|P51|AILA 自主显微镜／Mandal 等，耶拿大学|2024\-12，arXiv|2501\.10385|LLM agent 实时操控 AFM 并依成像动态调整策略，仪器 agent 需要流式感知\-在线重规划|
|P52|UniLabOS／Gao 等|2025\-12，arXiv|2512\.21766|自主实验室「AI 原生操作系统」：统一调度设备/数据/agent/流程的资源层抽象|

## 主题十：知识图谱/数据库/工作流引擎（P53–P58）

|编号|标题 / 作者机构|年份/venue|ID|核心贡献|
|---|---|---|---|---|
|P53|BioPlanner／O'Donoghue、Rodriques 等，FutureHouse\+牛津|2023\-10，EMNLP 2023|2310\.10632|从 1000\+ Nature Protocols 提炼协议做规划自动评测，规划层应有协议知识库参照|
|P54|From Prompt to Pipeline／Alam、Roy，萨斯喀彻温大学|2025\-07，arXiv|2507\.20122|对接 Nextflow/Snakemake：LLM 负责意图与 DAG 草图，引擎负责确定性执行与可复现，职责分离|
|P55|MCP\-Native Graph Planning Biomedical Agent／Chen、Zhou 等，KAUST 等|2026\-06，arXiv|2606\.04494|MCP 原生工具生态 \+ 显式图规划替代纯提示规划，执行图可检查、可恢复|
|P56|HypoAgent／Gao、Song 等，HKUST|2026\-05，arXiv|2605\.31370|在知识图谱上交互式溯因（abductive）生成假设，KG 是推理操作空间而非仅检索后端|
|P57|GRASP 系统药理学图推理 agent／Bazgir 等|2025\-12，arXiv|2512\.05502|KG \+ 药物 \+ agent \+ 人在回路，高风险推理须预设人类介入断点、路径可读可否决|
|P58|AgentCo\-op／Shen、Ma 等，CMU|2026\-05，arXiv|2605\.20425|检索已有工作流组合合成可互操作多 agent 工作流，工作流语料库是关键基础设施|

## 主题十一：生物医学临床 Agent（P59–P64）

|编号|标题 / 作者机构|年份/venue|ID|核心贡献|
|---|---|---|---|---|
|P59|MedAgents／Tang、Gerstein 等，耶鲁等|2023\-11，ACL 2024 Findings|2311\.10537|把多学科会诊（MDT）映射为多角色 agent（分科\-会诊\-汇总）|
|P60|MDAgents／Kim 等，KAIST \+ Google|2024\-04，NeurIPS 2024|2404\.15155|按病例复杂度自适应决定协作 agent 数量/角色，准确率与成本权衡，需要复杂度路由层|
|P61|Agent Hospital／Li、Zhang 等，中国人民大学等|2024\-05，arXiv|2405\.02957|可演化虚拟医院，agent 接诊中积累经验自进化；进化知识须真实性校验后才能用|
|P62|AgentClinic／Schmidgall、Moor 等，JHU/ETH|2024\-05，arXiv|2405\.07960|多模态模拟临床环境评测主动获取信息（下一步问什么/测什么）的能力|
|P63|MedAgent\-Pro／Wang 等|2025\-03，arXiv|2503\.18968|循证推理型 agentic workflow，每步诊断推理都要有证据支撑|
|P64|Evo\-MedAgent／Shen 等|2026\-04，arXiv|2604\.14475|临床 agent 具备记忆/反思/改进，把一次性诊断升级为跨病例持续学习|

## 主题十二：长时记忆、持续学习与知识时效更新（P65–P69）

|编号|标题 / 作者机构|年份/venue|ID|核心贡献|
|---|---|---|---|---|
|P65|MemGPT／Packer、Stoica 等，UC Berkeley|2023\-10，arXiv|2310\.08560|操作系统虚拟内存式分层管理上下文，主/外部记忆自主换页，突破上下文窗口|
|P66|LLM Agent 记忆机制综述／Zhang、Chen 等，中国人民大学等|2024\-04，arXiv|2404\.13501|记忆获取/组织/存储/检索/更新全生命周期分类法，指导写入/过期/遗忘设计|
|P67|A\-MEM／Xu、Zhang 等，中国人民大学|2025\-02，arXiv|2502\.12110|agentic memory：记忆条目自动组织、互相链接、动态演化（类 Zettelkasten）|
|P68|Mem0／Chhikara 等，Mem0\.ai|2025\-04，arXiv|2504\.19413|生产级可扩展独立长期记忆层，同时提准、降延迟、降 token，服务多个 agent|
|P69|Scientific Agent Skills／Kassis、Agarwal 等，K\-Dense Inc\.|2026\-08，arXiv|2609\.00065|163 流程/16 实践领域的程序性知识技能库，把「领域认可的正确做法」编码为可加载技能，不改权重即可持续更新|

## 趋势总结：论文证据共同指向的八个工程方向

1. **行动空间自动构建是规模化前提**（P05）：手工枚举工具不可扩展，数据湖事实接地是压制生物事实幻觉的主要架构手段。

2. **规划与执行必须双环解耦、验证独立**（P23）：验证者不得由生成者自任，才能拦截长程错误传播。

3. **发现是搜索而非单链推理**（P16/P20）：显式维护候选假设/实验树，保留分支与剪枝依据，以原理约束做不确定性消减。

4. **可靠性来自硬约束而非格式要求**（P12/P13）：逐句引用接地、多库交叉自验证应做成系统级硬门。

5. **可复现依赖确定性工作流引擎**（P54）：LLM 画 DAG，Nextflow/Snakemake 确定性执行；代码轨迹须可回放（P22/P41）。

6. **协作深度按复杂度自适应**（P60），结构化交接物 \+ 共享黑板替代自由闲聊（P08/P29）。

7. **记忆分层 \+ 外部进化优先**（P65–P69、P36）：工作/情景/语义/程序记忆分层，优先以技能库与外部记忆做可回滚进化。

8. **评测从题库走向环境、自主度是连续谱**（P43/P46），湿实验动作必须符号化安全约束、人在预设断点（P47/P57）。

# 现有方案痛点分析：九大痛点全部来自调研事实

## 痛点逐项剖析

### 痛点 1：工具碎片化，「动作空间」工程又重又脆

Biomni 离线 action discovery 构建的 E1 环境重（数据湖约 11GB），README 自认「many current tools are not optimized」、conda 与大量 R/CLI 依赖存在已知包冲突需手动补装；ChemCrow 公开版因商业 API 限制只含 12/18 工具；DrugPilot 把「工具孤岛、需人工切换」列为药物研发首要痛点；Bota SAION 宣称 316 工具但刚发布不可独立验证。本质是手工枚举工具不可扩展、接口异构、失败模式无人沉淀，工具数量沦为宣传口径。

### 痛点 2：生物数据高度异构，通用 LLM 不懂「专业做法」

数据横跨序列、结构、单细胞、空间组学、文献、EHR、仪器流。Scientific Agent Skills（P69，163 流程/16 领域）直指「代码能跑但做法不专业」；LLM4Cell（P04）结论是组学 agent 壁垒在分析流程正确编排；Genentech SpatialAgent 不得不预置 17 个技能模板保真；Agent Rosetta（P31）证明纯 prompt 工程不够、必须抽象专用环境与 DSL。

### 痛点 3：幻觉与不可复现是行业级硬伤，能力基线仍很低

BixBench 上 Claude 3\.5 Sonnet 开放式生信任务仅约 17%、GPT\-4o 仅 9%、多选题不优于随机；BixBench3 13 个前沿模型最高仅 0\.48 分且「数据越大越差」；Sakana AI Scientist 第三方复现 42% 实验代码跑不通、误判新颖性、引用幻觉；MLAgentBench 总结「长程规划失败、进度幻觉」模式；DeepMind 自称面临科学发现的「验证瓶颈」。

### 痛点 4：多组学整合停留在单点工具，缺统一编排与统一数据模型

单细胞是最拥挤垂直赛道却同名混乱，CellForge 仅覆盖 scRNA/scATAC/CITE 且处早期；跨模态（基因组\+转录组\+蛋白\+空间\+表型）整合无成熟通用 agent；国内灵枢细胞只覆盖全转录组尺度扰动预测、达摩灵枢仍公测。

### 痛点 5：湿实验闭环门槛高、开源不完整，绝大多数系统止于干实验

Coscientist 完整系统出于安全未公开；生物侧成熟闭环主要在产业界且闭源（晶泰年报披露 multi\-agent 每周自主编排上万次合成、华大智造 PrimeGen 四智能体闭环登 Nature Biomedical Engineering）；学术开源湿实验闭环（BioMARS、Agentic Lab、iBioFAB）均早期。调研总判断：当前最成熟商业价值仍是干实验。

### 痛点 6：长期记忆普遍薄弱，无跨课题积累标准方案

Biomni 只有会话内 ReAct state \+ RAG，长期记忆「未找到公开证据」；ChemCrow、CellVoyager、Coscientist 均仅链内/任务内记忆；全调研显式长期记忆仅 MIT SciAgents（AutoGen teachability \+ ChromaDB）等极少数；MemGPT/A\-MEM/Mem0 提供了方法但尚未成为生物 agent 标配。**这是最重要的差异化机会点。**

### 痛点 7：领域知识时效性差，文献/数据库更新跟不上

NCBI、Ensembl、AlphaFold DB 等按周/月更新而模型权重有知识截止日；PaperQA2（P13）、OpenScholar（P14，4500 万论文库）证明专用检索索引 \+ 查询自反馈才可靠；Biomni Know\-How Library 属静态库；自进化综述（P36）主张优先走「参数不变、外部记忆/技能库进化」的可回滚路线。

### 痛点 8：评测碎片化、过程不可观测、厂商宣称不可独立验证

评测正从静态题库（Eval1 433 例、BioProt、LitQA）→真实任务（BixBench、ScienceAgentBench、CellBench）→仓库级科学契约（SWE\-bench Science）→研究级全流程（BixBench3）快速演进；国内多数药物研发 agent 不开放注册、只能 BD 接触，独立评测困难是行业最大可验证性风险，「全球首个/唯一」多为一方宣称。

### 痛点 9：合规与数据隐私是国内硬门槛，闭源前沿模型不可用

国外旗舰高度绑定 Claude/GPT/Gemini，Google 系全闭源仅 MedGemma 开放权重；国内人类遗传资源管理条例、数据安全法、个人信息保护法对基因/临床数据出境与第三方调用有强约束；主流路径因此是「自研垂域 \+ 纳管 DeepSeek/Qwen 开源」或「专通融合」，剂泰 AiTEM 落地恒瑞采用本地化部署；Coscientist 专章讨论双重用途拒绝与提示注入防护，说明行为安全必须设计在内。

## 痛点\-解法总览

|\#|痛点|关键证据|BioMesh 对应机制|详见章节|
|---|---|---|---|---|
|1|工具碎片化|Biomni E1 重且脆、ChemCrow 残缺|持续动作发现 \+ MCP 注册中心|6\.4|
|2|数据异构/不专业|P69、P04、P31|领域 DSL \+ 技能库 \+ 统一数据模型|6\.4/6\.7|
|3|幻觉/不可复现|BixBench 17%、Sakana 42% 跑不通|证据接地 \+ 独立验证环 \+ 工作流引擎|6\.3/6\.5/6\.9|
|4|多组学整合弱|单细胞赛道拥挤却单模态|统一对象模型 \+ 跨模态 KG|6\.4/6\.7|
|5|湿实验闭环缺失|Coscientist 闭源、PrimeGen 闭源|湿实验适配层 \+ 主动学习|6\.6|
|6|长期记忆薄弱|仅 SciAgents 等极少数|三类记忆混合层|6\.7|
|7|知识时效|P13/P14/P36|文献追踪 \+ 增量更新 \+ 版本过期|6\.7|
|8|评测缺失|BixBench3、国内不可独立验证|三层评测 \+ 可观测|6\.9|
|9|合规隐私|闭源依赖、HGR/数安法|分级路由 \+ 私有化 \+ 审计|6\.8/6\.10|

# BioMesh 架构设计

## 设计总纲：一句话架构与五个核心主张

**一句话定义**：BioMesh 是一套「统一动作空间 \+ 动态组队多智能体 \+ 三类长期记忆 \+ 确定性工作流引擎 \+ 干湿双闭环 \+ 全程证据接地与评测治理」的生物医学分析智能体平台，把「会聊天的模型」升级为「可复现、可审计、能进化、能做湿实验闭环的数字科研团队」。五个核心主张：①动作空间是第一竞争力且必须持续自动生长（对标并超越 Biomni 离线一次性 action discovery）；②规划与执行解耦为双环、验证环独立于生成环（P23）；③记忆是标配基础设施而非外挂（补齐仅 SciAgents 等极少数有长期记忆的行业空白）；④一切事实性结论必须证据接地、一切计算必须可复现（P13/P12 硬约束 \+ P54 确定性底座）；⑤自主度是连续谱，人在关键门、合规在底座（P02/P57 \+ 国内合规私有化前提）。

## 总体架构：L0–L6 七层分层

### 分层架构图

```text
┌──────────────────────────────────────────────────────────────────────────┐
│  L0 交互与协同层  对话/Notebook/报告 · 人在回路审批台 · IM(飞书/钉钉) · API  │
├──────────────────────────────────────────────────────────────────────────┤
│  L1 感知/知识层：意图理解·需求澄清 · 任务分类与复杂度评估 · 多模态解析       │
│   领域知识：文献索引 · 生物知识图谱(KG) · 数据库目录 · 协议/技能库           │
├──────────────────────────────────────────────────────────────────────────┤
│  L2 规划层（外环：慢思考）：Orchestrator 总控 · 任务分解(图规划) · 动态组队  │
│   预算/风险评估 · 假设空间树搜索 · 原理/约束过滤器(P20)                      │
├──────────────────────────────────────────────────────────────────────────┤
│  L3 执行层（内环：快执行）：专职 Agent 群 · CodeAct 执行器 · ReAct 循环       │
│   工具调用 · 子任务级自调试                                                  │
├──────────────────────────────────────────────────────────────────────────┤
│  L4 工具/数据层（统一动作空间 E1+）：MCP 工具注册中心 · 数据库连接器         │
│   分析工具 · 专业预测模型服务 · 代码沙箱 · 工作流引擎 · 湿实验设备驱动        │
├──────────────────────────────────────────────────────────────────────────┤
│  L5 记忆层（横切所有层）：工作记忆 · 情景记忆 · 语义记忆(向量+KG)             │
│   程序记忆(技能库) · 记忆版本/过期/遗忘 · 共享团队记忆                        │
├──────────────────────────────────────────────────────────────────────────┤
│  L6 评测与治理层（横切、硬门而非旁路）：证据接地 · 科学契约 · 三层评测        │
│   全链路追踪 · 数据分级/脱敏 · 行为审计 · 双重用途护栏 · 权限与审批           │
└──────────────────────────────────────────────────────────────────────────┘
```

### 依赖与数据流视图

```mermaid
flowchart TB
    U[用户/PI] --> L0[L0 交互协同层]
    L0 --> L1[L1 感知知识层: 澄清+复杂度评估]
    L1 --> L2[L2 规划层 Orchestrator: 图规划+动态组队]
    L2 -->|子任务/结构化交接物| L3[L3 执行层 Agent 群]
    L3 <-->|CodeAct/工具调用| L4[L4 工具数据层 MCP注册中心]
    L4 --> DB[(生物数据库/文献)]
    L4 --> SBX[代码沙箱]
    L4 --> WF[Nextflow/Snakemake]
    L4 --> WET[湿实验设备]
    L3 -->|产物| V[L6 验证/证据接地/科学契约门]
    V -->|不通过: 反思重试| L3
    V -->|通过| L2
    L2 -->|阶段成果/审批请求| L0
    L3 <--> M[L5 记忆层: 工作/情景/语义/程序]
    L2 <--> M
    L4 <--> M
    V --> AUDIT[(审计/追踪/评测仓)]
```

### 各层职责

- **L0 交互与协同层**：自然语言/文件/数据转任务，过程与产物交还用户，承载人在回路断点；含对话引擎、活 Notebook（对标 CellVoyager 活 Jupyter 体验）、带引用与轨迹回放的报告生成器、审批工作台、IM/API 网关（对标水木 Skills 经飞书/钉钉指挥）；最终输出可复现包（代码\+环境\+数据版本\+轨迹）。

- **L1 感知/知识层**：需求澄清 Agent（P08 证明面向湿实验生物学家必须内建）、任务分类器、复杂度路由器（P60 按复杂度决定协作深度）、多模态解析器（论文图表、电泳/显微图像、序列）、知识供给服务；输出结构化任务单（goal、约束、数据清单、风险等级、建议协作规模）。

- **L2 规划层（外环）**：Orchestrator 是唯一持有全局任务图的总控；图规划器以显式执行图替代脆弱的纯 prompt 规划（P55）；动态组队器；假设空间树（P16 树搜索保留分支与剪枝依据）；原理约束过滤器（P20 不确定性消减而非穷举）；预算与风险评估器。

- **L3 执行层（内环）**：专职 Agent 群在规划图约束下完成子任务，CodeAct「写\-跑\-错\-改」内循环（Biomni/CellVoyager/GenoMAS P22 共同验证的统一动作语言），局部 Self\-Refine（P34，设停止条件防无效润色）；输出结构化交接物（数据、代码、结论\+证据、置信度、caveat）。

- **L4 工具/数据层**：MCP 工具注册中心（自描述 schema、健康度、授权、成本）、数据库连接器、分析工具适配器、专业模型服务（AlphaFold 类预测模型作为被调用工具而非 agent）、代码沙箱、工作流引擎、湿实验设备驱动；每次调用回传结构化结果 \+ 元数据（来源、版本、耗时、置信度）。

- **L5 记忆层（横切）**：见 6\.7。

- **L6 评测与治理层（横切、硬门）**：证据接地校验器（事实论断必须挂数据库/文献条目否则打回）、科学契约校验器（SWE\-bench Science 式单位/坐标/数值不变量）、独立验证 Agent（GeneAgent 式多库交叉核验 P12）、评测回归、追踪指标、数据分级脱敏、行为审计、双重用途与提示注入护栏。**核心原则：验证环独立于生成环（P23），验证者不得由生成者自任。**

## 多 Agent 协作拓扑：1 总控 \+ 8 类专职 \+ 1 独立验证域

### 角色划分与设计依据

|角色|职责|主要工具/知识|设计依据|
|---|---|---|---|
|**Orchestrator 总控**|全局图规划、组队、调度、预算与终止决策|任务图、记忆、路由表|Biomni 单主控 \+ P55 图规划|
|澄清/需求 Agent|交互式补齐实验设计要素、判定问题是否良定义|问卷模板、技能库|P08|
|文献 Agent|检索、精读、带引用综合、新颖性判断|PaperQA2 式管线、OpenScholar、S2/PubMed|P13/P14/P18|
|生信分析 Agent|组学流水线编排与代码实现|Scanpy/Seurat/BLAST/HMMER、工作流引擎|P21/P22|
|统计 Agent|检验选择、多重校正、功效分析、数值不变量核查|R/statsmodels、统计技能|P69 know\-how|
|蛋白/药物 Agent|结构预测、对接、ADMET、重定位、分子操作|RDKit、AF\-DB、Rosetta DSL、QSAR|P10/P27/P31|
|实验设计 Agent|湿实验方案、sgRNA/引物/panel 设计、主动学习选实验|协议库、CRISPR\-GPT、BacterAI|P49/P50|
|假设 Agent|KG 上溯因/图推理生成可证伪假设、维护假设树|生物医学 KG|P07/P16/P56|
|写作 Agent|报告/论文/方法学撰写，逐句挂引用|模板、引用库|P19|
|反思 Agent（元评审）|模拟严苛审稿人，批判偏差、检查替代解释|锦标赛排序|P17/P33|
|**独立验证域**|多库自验证、科学契约、复跑、对抗红队（非生成序列）|18 库交叉、沙箱复跑|P12/P23|

关键差异化：**验证域在组织上独立**，绩效以「拦下多少错误」计、不与生成速度挂钩，从机制上消除 co\-scientist 式「自评自高」风险。

### 混合 Mesh 拓扑：层级骨架 \+ 动态组队 \+ 局部辩论

```mermaid
flowchart TB
    O[Orchestrator 总控: 持有全局任务图]
    O --> C[澄清Agent]
    O --> TEAM{动态组队器: 按复杂度/风险组队}
    TEAM --> T1[文献小队]
    TEAM --> T2[生信+统计小队]
    TEAM --> T3[蛋白/药物小队]
    TEAM --> T4[实验设计小队]
    T1 -.共享黑板/团队记忆.-> T2
    T2 -.共享黑板.-> T3
    T2 --> H[假设Agent: KG溯因]
    H -->|候选假设种群| DEB[局部辩论: 生成vs反思 锦标赛]
    DEB --> RANK[排序/选择 P17]
    T1 --> V[[独立验证域: 多库核验/科学契约/复跑]]
    T2 --> V
    T3 --> V
    T4 --> V
    V -->|驳回+结构化错误单| TEAM
    V -->|通过| W[写作Agent]
    W --> O
    HUM((人类PI)) -.关键门审批.-> O
    HUM -.急停/纠偏.-> T4
```

- **层级骨架**：Orchestrator 是唯一全局协调者，保证任务图一致、状态不发散（P09 长程任务必须持久化课题状态）。

- **动态组队**：按复杂度/风险决定启用哪些小队、几个实例、是否并行蜂群（药物大搜索空间用 swarm 并行 \+ 多样性保持，P30）；简单任务走单 agent 直连，避免 P60 指出的「简单问题过度协作」。

- **局部辩论**：只在「没有唯一答案、依赖经验」的决策点（分辨率选择、假设取舍，P25）触发生成\-反思锦标赛，而非全程辩论，控成本。

- **自组织**：团队结构随阶段与失败信号增删角色（P09），并可被 EvoAgent（P35）式进化离线优化。

### 通信机制与任务分配

通信采用**结构化消息 \+ 共享黑板（blackboard），禁止自由闲聊式协作**：agent 间只传递类型化交接物（TaskSpec / DataArtifact / Claim\+Evidence / Critique），对标 P08「交接物结构化」；共享团队 RAG 黑板避免重复检索与事实分歧（P29）。消息总线基于 LangGraph state channel，事件落日志，长任务用持久化队列（Celery/Kafka 类）支撑数天–数周运行。任务分配五原则：能力匹配、成本\-延迟感知（小模型优先）、数据隔离约束（合规等级决定谁能碰数据）、失败亲和（同类失败不再分给同一策略）、并行探索按信息增益分配（P49）。终止收敛：全局预算（token/时间/实验次数）\+ 不确定性收敛判据（P20）\+ 反思无新增信息即停（P34）。

## 规划\-执行\-反思\-自我改进回路（双环闭环）

```mermaid
flowchart LR
    A[理解/澄清] --> B[图规划+组队]
    B --> C[执行: CodeAct写跑错改]
    C --> D{独立验证门}
    D -- 不通过 --> E[反思: 结构化错误归因]
    E -->|策略级失败: 回到B重规划| B
    E -->|执行级失败: 回到C换策略| C
    D -- 通过 --> F[阶段整合/假设更新]
    F --> G{任务完成?}
    G -- 否 --> B
    G -- 是 --> H[产出+可复现包]
    H --> I[沉淀: 记忆/技能/工具画像更新]
    I -.反哺.-> B
```

**闭环四要点**：①两级失败判定——执行级失败（报错、QC 不过、统计假设不满足）内环重试，策略级失败（路线错误、证据矛盾、假设被证伪）升回外环重规划并保留剪枝分支与理由（P16）；②Reflexion 式语言强化——每次失败生成结构化反思卡（错误类型、根因、规避动作）写入情景记忆，错误类型学对标 P26「规划错/工具错/生物学错」；③证据闭环——每个 Claim 必须带 Evidence 指针（PMID/数据库条目 ID/产物哈希），无证据论断在验证门直接打回，把 P13 逐句引用从格式要求升级为硬约束；④阴性结果也是反馈——写入记忆并触发假设树更新（P48/P49 主动学习范式）。

### 三层自我改进（外部进化优先、可回滚，P36）

- **L\-A 技能库进化（最轻、默认开启）**：成功轨迹抽象为可复用技能（如「单细胞标准分析 SOP」「GWAS 因果基因优先级流程」），对标 P69（163 流程）与水木 OpenBioMed Skills（45 项）；新技能经「历史任务回放集验证 \+ 人类审查」后入库、带版本、可回滚（P37）。

- **L\-B 工具自动发现与画像进化（持续 action discovery）**：离线定期扫描 NCBI/EBI/bioconda/PyPI/GitHub trending、bio\.tools、MCP 市场，LLM 抽取用途/输入输出/失败模式生成 MCP 适配草案，沙箱跑金标准小任务验证后注册；在线记录每次调用成功率/耗时/成本形成工具画像供路由；P58 式检索已有工作流组合复用。

- **L\-C 轨迹强化学习（最重、离线批量）**：积累经标注的成败轨迹，走 Biomni\-R0（Qwen\-32B 基座 RL、开放权重）与 Aviary 验证过的路线训练领域专用中小模型承担高频子任务；模型更新走独立离线评测门，不在线热更新。团队结构以历史课题表现为适应度用 P35 离线进化。

### 失败恢复与重试策略

同一子任务最多 N 次且策略必须不同（换模型/工具/参数/分解方式），禁止原样重试；任务图每节点完成后持久化 checkpoint（LangGraph checkpointer），任意节点可崩溃续跑（P09）；降级链为「工具失效→同类替代→纯代码实现→请求人工；模型超时/限流→小模型兜底→排队」；外部查询与计算任务带缓存键（查询\+版本哈希）实现数据级幂等；反思循环无信息增益或节点互相驳回超阈值时自动升级人类介入。

## 生物领域工具链与知识库接入（统一动作空间 E1\+）

### 数据库连接器清单

所有连接器统一封装为 \{name, version, 输入 schema, 输出 schema, 速率限制, 授权/许可, 缓存策略, 失败模式, 证据字段映射\}，自然语言→结构化查询并以独立检索 LLM 包装（对标 Biomni ToolRetriever/qa\_llm）；多库交叉查询是验证域标准动作（GeneAgent 用 18 库显著降幻觉）。

|类别|数据源|典型用途|
|---|---|---|
|文献/引文|PubMed/Europe PMC、Semantic Scholar、bioRxiv/medRxiv、OpenAlex|文献检索、引用接地、新颖性|
|基因/变异|NCBI Gene/dbSNP、Ensembl、gnomAD、ClinVar、GWAS Catalog|变异注释、因果基因优先级|
|功能/通路|GO、KEGG、Reactome、MSigDB、InterPro|富集、功能解释（GeneAgent 4 类 API 范式）|
|蛋白|UniProt、InterPro、AlphaFold DB、PDB/EMDB|蛋白注释、结构调取|
|组学数据|GEO、ArrayExpress、TCGA/cBioPortal、Single Cell Portal、CellxGene/HCA、PanglaoDB|数据集发现与下载|
|药物/靶点|Open Targets、ChEMBL、DrugBank、Guide to Pharmacology|药物重定位、成药性|
|序列服务|NCBI BLAST、HMMER（EBI）、UCSC Genome Browser API|同源搜索、结构域|

### 分析工具、领域 DSL 与 MCP 标准化

分析工具以「受控工具 \+ 自由代码」两种形态提供：单细胞/转录组（Scanpy、Seurat、scvi\-tools、harmony、celltypist）；序列比对（BLAST、HMMER、samtools、bwa/STAR）；蛋白化学（RDKit、Open Babel、BioPython、MDTraj、Rosetta）；统计/ML（statsmodels、scikit\-learn）；专业预测服务（AlphaFold/AlphaGenome 类、HelixFold 类、ADMET/QSAR）一律以工具节点被调用。对 RosettaScripts、Nextflow 模块声明、富集参数空间等提供合法动作空间内的**领域 DSL**（P31 结论），LLM 只能产出通过 schema/语法校验的 DSL。

协议层以 **MCP（Model Context Protocol）为骨干**：所有工具/数据源/内部服务以 MCP 暴露，平台同时作为 MCP host（消费工具）与 MCP server（向科研团队既有系统输出能力）；注册中心带语义嵌入，规划时先做工具检索再绑定；遗留 CLI/R 包用 sidecar 适配器包装，商业 API 标注许可与成本，缺失能力显式标注而非静默降级（吸取 ChemCrow 12/18 残缺教训）；多工具结果冲突时按「官方 curated \> 预测模型、版本新旧、样本量」权威层级仲裁并显式呈现分歧（P10）。

### 生物知识图谱（Bio\-KG）构建与更新

本体骨架复用 GO、HPO、DOID、Uberon、ChEBI、Reactome、DrugBank 关系，实体覆盖基因/转录本/蛋白/疾病/药物/通路/细胞类型/表型/实验。构建管线：权威库结构化导入→文献三元组抽取（LLM \+ 关系置信度）→跨库 ID 映射实体对齐（解决多组学 ID 异构）→人工/验证域抽检；每条边带来源、时间、置信度、版本，被撤回/推翻的关系标记失效而非物理删除。存储采用图数据库（Neo4j/Neptune 类）\+ 向量库联动的「图上结构化推理 \+ 向量模糊召回」混合层（P07/P56，弥补全行业无 KG\-向量混合标配的空白）。

## 代码执行与可复现工作流

### 三级代码沙箱隔离

- **L1 轻沙箱（默认，毫秒级）**：常驻 Jupyter kernel（ipykernel），进程级隔离 \+ CPU/内存/时长限额 \+ 白名单网络，用于探索性「写\-跑\-看」，对标 CellVoyager 活 notebook 与 SWE\-agent ACI 范式。

- **L2 容器沙箱（重计算）**：每任务起一次性容器（Docker/firecracker\-microVM 类），只读镜像、独立工作区、无外网或出网代理审计。

- **L3 集群/HPC 作业**：大单细胞、全基因组、分子动力学提交 Slurm/K8s 队列异步轮询。

统一约束：禁止任意 pip/conda 写系统环境（锁定镜像或任务级虚拟环境）；文件系统分层（输入只读、工作区可写、产物登记）；所有命令、stdout/stderr、产物哈希入轨迹。

### LLM 画 DAG，工作流引擎确定性执行（关键抉择）

依据 P54 的职责分离结论：自然语言任务→生信 Agent 生成分析 DAG 草图（步骤\+参数\+依据）→统计/验证 Agent 审查参数合理性→编译为 Nextflow/Snakemake/WDL 流程（模块来自版本化流程库，nf\-core 类）→引擎在容器中确定性执行（每进程镜像锁定）→执行日志/溯源图回灌→报告自动生成。探索性任务走 L1/L2 自由 CodeAct；**需要复现/发表/交付的正式分析必须编译为工作流引擎流程**，探索成功的 notebook 可由 agent 重构成流程模块，二者互相转化。优先 Nextflow（云/HPC 可移植、nf\-core 成熟），兼容 Snakemake/WDL/CWL；流程模块作为程序记忆入库检索复用（P58）。

### 可复现性保障：四锁一轨迹

1. **环境锁**：镜像 digest 锁定 \+ conda/uv lock \+ R renv lock，报告附环境清单。

2. **数据锁**：输入登记来源、下载日期、版本/快照 ID（Ensembl release、GEO accession、AF\-DB 版本），原始数据只读、内容寻址（哈希）。

3. **参数锁**：随机种子、过滤阈值、分辨率、检验参数全部显式记录。

4. **模型/提示锁**：每次调用记录模型名\+版本\+温度\+提示模板版本。

5. **完整轨迹**：规划图、每次工具调用、代码、输出、反思、审批构成可回放 trajectory（P22/P41），最终交付**可复现研究包**（数据清单\+环境\+流程\+轨迹\+报告），直接回应 Sakana 42% 代码跑不通的行业问题。

## 人机协同与湿实验闭环

### 人在回路（HITL）的六个预设介入点

依据自主度连续谱（P02）与 GRASP（P57），介入是预先编排进任务图的节点而非事后审批：

|介入点|触发条件|人做什么|
|---|---|---|
|任务定义门|问题不良定义/缺关键材料|澄清、补数据、定边界（P08）|
|方案门|实验方案/分析策略确定前|审 DAG、改参数、选路线|
|关键决策门|无唯一答案的经验判断（分辨率、假设取舍，P25）|在带理由的候选中拍板|
|湿实验放行门|任何物理实验/耗材消耗前|批准、改剂量、急停（P47 安全范式）|
|结论发布门|对外报告/投稿/临床相关结论|终审、背书|
|随时纠偏|用户主动|每 N 步暂停接受反馈（CellVoyager 模式）|

### 湿实验设备调度（干\-湿闭环）

参考 Coscientist（Opentrons/云实验室 API）、A\-Lab（17 天 41 材料闭环）、华大智造 PrimeGen（四 agent \+ αLab 数字孪生排产）、UniLabOS（P52 操作系统级抽象）：①**设备抽象层 Lab\-Driver**——为 Opentrons（OT\-2/Flex Python Protocol API）、液体工作站、PCR/qPCR、测序仪、成像设备（P51 实时感知）、酶标仪写统一驱动，向上暴露标准动作（移液、孵育、读板、成像、测序下单）与状态（占用/进度/故障/耗材余量）；②**协议编译**——实验方案经 BioPlanner 式协议知识库（P53）对齐后编译为设备脚本，先在数字孪生/仿真中干跑（对标 αLab Studio）；③**安全层（硬约束）**——动作白名单、危险试剂/双重用途拒绝、提示注入检测、物理急停、双人放行，BioProAgent 神经符号约束把物理合规率从 ReAct 的 21% 提到 95\.6%，证明约束必须符号化、显式化；④**队列排产**——异步实验队列、耗材/设备冲突调度、失败重试与人工接管（P48）。

### 结果回传、主动学习与数据飞轮

仪器输出经 Observer 子 agent（可含视觉判读，对标 Agentic Lab ObserverVision）结构化后回灌任务图并自动 QC；以信息增益/不确定性消减为目标选下一批实验（P49 BacterAI、PerTurboAgent panel 排序），在昂贵湿实验中最大化每次实验信息量；湿实验结果→更新 KG/记忆/模型→改进下一轮假设与方案，形成 A\-Lab 式自驱动闭环，但所有物理动作保留人类放行门，自主度按实验室能力分级开放。

## 记忆与知识更新机制（核心差异化）

### 三类（四层）记忆架构

```mermaid
flowchart TB
    subgraph 工作记忆
    WM[会话State/任务图/当前黑板: 受上下文窗口管理, MemGPT式换页 P65]
    end
    subgraph 长期记忆
    EM[情景记忆: 历史课题/轨迹/反思卡, 向量库+结构化索引]
    SM[语义记忆: 生物KG+文献向量+事实库, Neo4j × 向量库混合]
    PM[程序记忆: 技能库/工作流模块/工具画像, Git式版本管理]
    end
    WM -->|摘要/沉淀| EM
    EM -->|抽象规律| SM
    EM -->|抽象规律| PM
    SM -->|检索召回| WM
    PM -->|检索召回| WM
    SM -.增量更新.-> LIT[文献自动追踪管线]
```

- **工作记忆（短期）**：当前会话与任务图状态，超限自动摘要换页（P65），保证长任务不爆上下文。

- **情景记忆**：历史课题、完整轨迹、成败案例、Reflexion 反思卡（P33）、人类反馈，按「课题\-子任务\-决策点」层级组织，支持跨课题回忆「上次类似分析怎么做的」（CellVoyager 仅任务级，本架构升级为跨课题）。

- **语义记忆**：Bio\-KG \+ 文献向量库 \+ 事实库混合体（超越 SciAgents 仅 ChromaDB 文本嵌入的朴素方案），记忆条目按 A\-MEM（P67）自动互相链接、动态演化、自动摘要。

- **程序记忆**：技能库（P69）、可复用工作流（P58）、工具画像、提示/团队模板，Git 式版本管理。

工程上记忆作为**独立基础设施**服务所有 agent（Mem0 P68：独立记忆层同时提准、降延迟、降 token），并做团队级共享记忆（课题组/公司跨成员沉淀，P29 共享 RAG 减少重复劳动）。

### 跨会话沉淀流程与知识时效更新

任务结束触发沉淀流水线：轨迹去敏→抽取可复用技能候选与事实三元组→与既有记忆去重/冲突检测（矛盾时保留两版本并标注证据强弱）→验证域抽检→人类可审查后写入→建立双向链接（P67）；用户对自己的记忆可见、可编辑、可彻底删除（满足隐私控制与个保法要求）。文献自动追踪：订阅 PubMed/Europe PMC（关键词 \+ MeSH）、bioRxiv 新文、目标期刊目录、数据库 release note、被引/撤稿监测；日/周级增量管线（抓取→去重→PaperQA2 式分块精读取证→KG 增量三元组→向量索引更新→生成领域动态简报推送）；每条记忆带「获取时间/来源版本/有效期」，到期复核，模型知识截止日之后的问题强制走检索（P14），被撤稿论文关联结论自动标红；坚持更新外部记忆与技能库而非频繁改模型权重的轻量可回滚路线（P36）。

## 模型路由策略

### 三级模型池：大模型规划、小模型执行、专用模型补位

|层级|候选模型|承担任务|
|---|---|---|
|前沿推理大模型|Claude/GPT/Gemini（非密场景）；DeepSeek\-R1/Qwen 长思考/国产顶配（合规场景）|Orchestrator 规划、复杂假设、反思、最终综合|
|领域/专用中小模型|Biomni\-R0 类自训模型、BioMedGPT\-R1（开源可商用）、MedGemma、ChatNT、自训生信代码模型|代码生成、查询改写、实体抽取、注释、结构化|
|轻量快模型|Qwen/Llama 小尺寸、embedding/rerank 模型|分类、路由、摘要、embedding、格式转换|

CellVoyager 已验证「执行模型与假设模型可分离」：规划/假设用强推理模型、写代码/数据处理用快模型可显著降本；数据库查询用独立便宜 LLM 包装（Biomni qa\_llm 模式）。路由器按「任务复杂度（P60）× 数据密级 × 延迟/成本预算 × 模型在该技能上的历史成功率」决策，支持「先小后大、不确定再升级」级联。

### 合规驱动的本地/云路由规则

```text
数据密级分级
 ├─ 公开数据(公开文献/公共数据库)        → 允许云端API(含境外前沿模型), 降本提速
 ├─ 内部非密(课题组一般分析)            → 优先本地模型, 可按策略用境内合规云API
 ├─ 敏感(未发表数据/商业管线)           → 强制境内私有/境内云, 不出专网
 └─ 高敏(人遗资源/可识别临床/患者数据)  → 强制完全本地私有化, 物理隔离, 禁任何外部API
```

路由决策本身写入审计；同一会话跨密级时做「数据最小化 \+ 脱敏后外发」；所有模型经 OpenAI 兼容端点统一抽象（vLLM/SGLang/Ollama 本地 \+ 云 API），模型可热插拔、A/B、灰度。国内合规场景选型：规划主力 DeepSeek\-R1 系/Qwen 长思考（备选 BioMedGPT\-R1）；生物专用 Biomni\-R0（SGLang 本地 tp 部署）、MedGemma、ChatNT/NT、HelixFold 类；小模型/嵌入选 Qwen 小尺寸、bge 系列；训练上用自身轨迹做领域后训练/RL（R0/Aviary 路线）形成机构专属小模型；抽象层保证「前沿模型换代即受益、被断供可全切国产/本地」。

## 评测与可观测性

### 三层评测体系

- **任务级（结果对不对）**：对接公开 benchmark 做回归——BixBench/BixBench3（P41）、ScienceAgentBench（P38）、LAB\-Bench/LABBench2（P40）、Biomni\-Eval1（433 例 10 类）、BioCoder（P11）、CellBench、BioAgent Bench、HeurekaBench（P45 假设质量多维评分）、DiscoveryBench（P42）、RE\-Bench（P43 自主度分级）；每次模型/提示/技能变更自动跑回归。

- **轨迹级（过程好不好）**：规划合理性、工具选择正确率、无效步数、重试次数、反思有效性、错误归因类型（规划错/工具错/生物学错，P26）、成本与延迟，中间步骤可回放（P41）。

- **产出级（交付可不可用）**：引用准确率/幻觉率（P13 零幻觉引用标准）、科学契约通过率（单位/坐标/数值不变量）、可复现率（干净环境一键复跑成功率，直击 Sakana 42% 失败）、专家盲评与一致性（P17）。

- **环境化评测**：构建隔离可复现「科学沙盒」做全行为观测（P46：未来竞争在环境工程而非题库），湿实验动作先在数字孪生评测安全性；自主度不做布尔判断，给出「何复杂度任务达到何级别人类水平、需几次介入」的细粒度结论（P43/P02）。

### 可观测性设计

结构化事件日志（任务/节点/工具/模型/数据版本）以统一 trace\_id 贯穿；OpenTelemetry 式分布式追踪把「一次问题→规划图→每个 agent→每次工具/模型调用→产物」串成可可视化、可回放、可 diff 的树；核心指标看板覆盖任务成功率、轨迹长度、token/成本、工具成功率画像、验证门拦截率、人工介入率、复跑通过率、知识命中率、模型路由占比、P50/P95 时延；在线监控结论证据覆盖率（无证据论断=事故）、KG/检索新鲜度与答案漂移；向 PI 暴露「推理时间线 \+ 证据链 \+ 不确定性」而非只给最终答案。

## 安全合规与数据隐私（国内场景）

### 数据分级、脱敏与私有化部署

**四级分类**：L0 公开数据；L1 内部一般数据；L2 敏感（未发表研究、商业管线、合作方数据）；L3 高敏（人类遗传资源、可识别个人健康/临床/EHR 数据）。全生命周期：采集登记来源授权→存储加密与访问控制→使用最小化→外发脱敏（去标识、泛化、k 匿名类，参照 P44 对 EHR 操作审计要求）→产物敏感标识自动检查→留存销毁；多租户间记忆、数据、向量库物理或逻辑隔离防串扰。三种部署形态：①**全本地私有化**（L2/L3 必选，vLLM/SGLang 本地开源权重，全栈内网、离线镜像交付，对应剂泰 AiTEM 落地恒瑞本地化实践）；②混合云（公开走云、敏感留本地，网关按密级强制分流）；③公有云 SaaS（仅公开数据/教学/演示，多租户强隔离）；支持信创/国产算力与国产 OS。

### 合规要求与行为安全护栏

- **人类遗传资源（HGR）**：遵循《人类遗传资源管理条例》及实施细则，采集/保藏/利用/对外提供的审批备案、不得违规向境外提供原始数据；架构上 L3 强制本地、出境硬阻断、合作研究台账与审批流内嵌。

- **《数据安全法》《个人信息保护法》《网络安全法》**：分类分级、合法性基础、最小必要、知情同意记录、个人权利（查阅/删除/更正——记忆系统必须支持用户级彻底删除）、数据出境评估。

- **科研伦理与知识产权**：临床相关结论不直接面向患者、需执业人员把关（与 AMIE「纯研究系统不直接面向患者」边界一致）；工具/数据库/协议记录授权与可商用性（Biomni Know\-How 范式），许可随产物携带。

- **行为审计与生物安全**：谁在何时对何数据调用何工具/模型、产出什么，全量不可篡改审计（P44）；危险病原体、毒素、增强致病性请求识别拒绝（P47 双重用途范式）\+ 人工复核；外部文献/数据库返回视为「不可信数据」而非指令，工具结果与指令通道分离防间接提示注入；权限最小化，外发/删除/物理实验/花钱等危险动作走审批白名单；异常批量下载、异常外发、越库访问实时告警。

## 技术选型建议

### 编排框架：LangGraph 主干 \+ AutoGen 局部辩论 \+ MCP 工具总线

**LangGraph（主编排，强推荐）**：显式状态图、条件分支、checkpointer 检查点/持久化/人机断点、流式可回放，与「图规划 \+ 双环 \+ 长程有状态 \+ HITL 断点」高度契合，Biomni 自身即用 LangGraph；**AutoGen** 用于局部多 agent 辩论/团队模拟（SciAgents 即基于 AutoGen），不用它做全局主控；CrewAI 仅用于固定流程轻量 demo。编排层与模型层、工具层解耦、框架可替换。

### 组件选型表

|层|组件|推荐选型|理由|
|---|---|---|---|
|数据知识|向量库|Milvus 为主，Qdrant/PGVector 轻量备选|团队级海量嵌入、私有化、国产友好|
|数据知识|知识图谱|Neo4j 社区版为主，大规模选 NebulaGraph（国产）|本体 \+ 多跳图推理成熟（P07/P56）|
|数据知识|关系/元数据|PostgreSQL|任务、工具画像、审计、版本元数据|
|数据知识|对象/数据湖|MinIO（S3 兼容）\+ 内容寻址|原始组学只读、产物哈希|
|数据知识|文献管线/记忆|PaperQA2 思路自研 \+ OpenAlex/Europe PMC；Mem0/A\-MEM 思想自研独立记忆服务|P13/P14 高可靠 RAG；P67/P68 独立于 agent 进程|
|执行算力|沙箱|Jupyter Kernel \+ Docker/Firecracker \+ Slurm/K8s|探索/批处理/HPC 三级隔离|
|执行算力|工作流引擎|Nextflow 主（nf\-core），Snakemake/WDL 兼容|P54 确定性执行与可复现|
|执行算力|模型服务|vLLM/SGLang \+ Ollama \+ LiteLLM 兼容网关|高吞吐本地推理、多供应商抽象限额|
|执行算力|消息队列|Redis \+ Kafka/Celery|轻状态 \+ 长任务/事件|
|前端交互|工作台/探索/报告/IM|React/Next\.js；内嵌 JupyterLab，Streamlit/Gradio 做原型；HTML/PDF/Word 服务端渲染；飞书/钉钉/企微机器人入口|任务图可视化、审批台、证据链、逐句引用可点击溯源|

**一套可落地的国内私有化参考栈**：LangGraph（编排）\+ AutoGen（辩论）\+ MCP（工具总线）\+ Qwen/DeepSeek/Biomni\-R0 本地模型（SGLang/vLLM）\+ Milvus \+ Neo4j \+ PostgreSQL \+ MinIO \+ Jupyter/Docker/Slurm 沙箱 \+ Nextflow \+ PaperQA2 式文献栈 \+ React 工作台 \+ OpenTelemetry 追踪；全栈可内网离线交付，公开数据场景再外挂云端前沿模型。

## 分阶段落地路线图

|阶段|目标与交付|验收标准|明确不做|
|---|---|---|---|
|**Phase 1（0–3 月）MVP**|跑通文献综合 \+ 单细胞/转录组标准分析 \+ 基因集功能解释三类高频干实验；L0 对话/Notebook/报告；LangGraph 单主控 \+ 文献/生信/验证三类 agent；MCP 接 15–20 核心数据源与 Scanpy/Seurat/BLAST/RDKit；L1/L2 沙箱；证据接地硬门 \+ 可复现包；Milvus\+PG \+ 短/情景记忆雏形；BixBench/Eval1/BioCoder 基线；云端\+本地双路由|标准单细胞分析端到端可复跑；事实结论证据覆盖率 ≥95%；建立可对比 benchmark 基线|多 agent 辩论、湿实验、长期 KG、自训练|
|**Phase 2（3–6 月）协作 \+ 生态 \+ 长期记忆**|动态组队与复杂度路由（P60）；假设/反思/统计/蛋白药物 agent 与局部锦标赛；持续动作发现 \+ MCP 注册中心（工具扩到 60\+ 带画像）；Bio\-KG 与三类长期记忆、跨会话沉淀、文献追踪；Nextflow 集成；AutoGen 局部辩论；三层评测与 OTel 看板；数据分级路由与私有化部署包|多组学（转录组\+蛋白/药物）联合任务；跨会话复用历史技能；私有化全功能可跑；benchmark 显著提升且成本下降|湿实验硬件闭环、自训模型|
|**Phase 3（6–12 月）湿实验闭环 \+ 自我进化**|Lab\-Driver（先接 Opentrons \+ 1–2 类仪器）、协议编译与数字孪生干跑、湿实验安全策略引擎与放行门、Observer 结果回传、主动学习选实验；技能库进化与工作流复用（P69/P58）；自有轨迹训练首个领域小模型（R0/Aviary 路线）；团队结构离线进化（P35）；对接 1 个真实自动化实验室试点|至少完成一个「计算假设→实验设计→机器人执行→结果回灌→假设更新」完整闭环；自训小模型指定技能性价比超前沿 API；湿实验动作 100% 过安全门|多租户商业化平台|
|**Phase 4（12 月\+）平台化与生态**|多租户科研云/机构平台、技能与工具市场（nf\-core 社区模式）、对外 MCP server、更多设备与组学模态（空间、表观、单细胞多组学、类器官）、CRO/药企合规版、开放评测沙盒与自建 benchmark、agent 团队模板市场；托管数天–数周长周期课题（P09）|从工具平台升级为组织级科研基础设施，形成「数据\-知识\-技能\-模型」持续进化飞轮|—|

## 典型任务时序：单细胞测序差异分析 \+ 机制假设

**场景**：用户上传一份肿瘤 scRNA\-seq 矩阵（10x，未发表，L2 敏感数据），要求比较治疗组与对照组的细胞组成和差异通路，找出最可能介导耐药的细胞亚群和机制假设，并给出可验证的后续实验建议。

```mermaid
sequenceDiagram
    participant U as 用户(PI)
    participant L0 as L0交互
    participant L1 as 澄清/路由
    participant O as Orchestrator
    participant LIT as 文献Agent
    participant BIO as 生信Agent
    participant STAT as 统计Agent
    participant HYP as 假设Agent(KG)
    participant EXP as 实验设计Agent
    participant V as 独立验证域
    participant MEM as 记忆层
    participant SBX as 沙箱/Nextflow
    participant DB as 数据库(MCP)
    participant R as 反思Agent
    participant W as 写作Agent
    U->>L0: 上传矩阵+问题(L2敏感→强制本地模型路由)
    L0->>L1: 任务单
    L1->>MEM: 检索同类肿瘤单细胞分析历史技能/反思卡
    L1->>U: 澄清3问(物种/基因组版本/分组/预期亚群)〔任务定义门〕
    U-->>L1: 补充信息
    L1->>O: 结构化任务单+复杂度中高→组队
    O->>O: 图规划: QC→整合→聚类注释→组成差异→差异基因→富集→通讯→KG假设→实验建议
    par 并行启动
        BIO->>SBX: 探索沙箱: Scanpy QC/过滤/双细胞/归一化/高变基因
        LIT->>DB: PubMed/OpenAlex 检索已知耐药机制(带PMID)
    end
    SBX-->>BIO: QC指标(线粒体比例/双细胞率)
    BIO->>STAT: 阈值与过滤策略是否合理?
    STAT-->>BIO: 建议阈值+依据(写入轨迹)
    BIO->>SBX: 整合(harmony/scvi)→聚类→UMAP
    BIO->>DB: 细胞注释: marker查CellxGene/Panglao/文献
    DB-->>BIO: 候选细胞类型+证据
    BIO->>V: 注释结果核验
    V->>DB: 多库交叉核验marker特异性(输出置信度 P24)
    V-->>BIO: 1个亚群标记模糊→置信度中,列替代解释
    BIO->>SBX: 组间组成差异(比例检验+多重校正)
    STAT->>BIO: 样本作为重复单位避免伪重复〔程序记忆技能〕
    BIO->>SBX: 分群差异表达→GSEA/富集(GO/Reactome/MSigDB)
    SBX-->>BIO: 差异基因表+富集结果
    BIO->>HYP: 耐药亚群X + 差异通路
    HYP->>MEM: 读取Bio-KG: marker-基因-通路-药物-疾病关系
    HYP->>HYP: KG溯因生成3条候选假设(路径+证据+可证伪预测) P56
    HYP->>R: 候选假设锦标赛
    R->>R: 模拟严苛审稿: 替代解释/混杂/样本量/批次,排序 P17
    R-->>HYP: 保留Top2淘汰1条(证据矛盾),保留剪枝理由
    LIT->>V: 机制文献结论与新颖性核查(逐句挂PMID)
    EXP->>MEM: 调CRISPR-GPT式技能+主动学习选首批扰动(P49/P50)
    EXP->>U: 湿实验方案+预算〔湿实验放行门,本任务仅出方案〕
    V->>SBX: 干净镜像复跑整条Nextflow(科学契约)
    V-->>O: 验证报告: 证据齐全/复跑一致/残余不确定性清单
    O->>W: 整合
    W->>U: 最终报告: 结论(逐句引用)+图表+假设图+实验建议+可复现包+caveat
    O->>MEM: 沉淀: 轨迹/反思卡/新技能候选/KG增量(去敏,可审查)
```

**数据流五要点**：①L2 密级全程本地模型，外发检索只发去标识的基因/通路名、不发原始表达矩阵；②探索在沙箱、正式分析编译为 Nextflow 由验证域在干净镜像复跑；③注释、统计、假设三处分别由独立验证域/统计 Agent/反思 Agent 交叉把关，错误不沿链传播（P23 双环）；④假设是 KG 上可追溯路径且每条带「如何被证伪」的预测（P07/P56/P45）；⑤全程轨迹、版本、参数、模型、两次人类介入入档，结束自动沉淀为程序/情景记忆。

## 关键设计决策与调研依据索引

|设计决策|调研依据|
|---|---|
|持续动作发现而非一次性建环境|Biomni action discovery 与其环境脆弱性|
|规划/执行双环、验证独立|K\-Dense Analyst P23；MLAgentBench 失败模式|
|证据逐句接地为硬约束|PaperQA2 P13；GeneAgent P12；Sakana 引用幻觉|
|LLM 画 DAG、引擎确定性执行|From Prompt to Pipeline P54|
|三类长期记忆 \+ KG/向量混合|MemGPT P65/A\-MEM P67/Mem0 P68；SciAgents 仅 ChromaDB 的不足|
|技能库程序记忆、外部进化优先|Scientific Agent Skills P69；自进化综述 P36|
|轨迹训练专用小模型|Biomni\-R0、FutureHouse Aviary|
|按复杂度自适应组队|MDAgents P60；AgentVerse P06|
|KG 上溯因生成可证伪假设|SciAgents P07；HypoAgent P56；HeurekaBench P45|
|湿实验白名单/急停/双人放行|Coscientist P47；BioProAgent 物理合规率|
|主动学习选下一个实验|BacterAI P49；A\-Lab P48；PerTurboAgent|
|实验室操作系统级设备抽象|UniLabOS P52；华大 αLab Studio|
|三层评测与环境化评测|BixBench3、Science Sandboxes P46、SWE\-bench Science|
|密级驱动本地/云路由、全私有化|国内「自研\+开源纳管/专通融合」实践；HGR/数安法|
|领域 DSL \+ 受约束环境|Agent Rosetta P31；SpatialAgent 17 模板|
|结构化交接物 \+ 共享黑板|BioAgents P08；RAG\-collab P29|

# 方案对比与优势总结

## BioMesh vs Biomni vs 国内平台：十二维对比

|对比维度|Biomni（开源旗舰）|Google co\-scientist|国内产业平台（晶泰/百图/华为云等）|BioMesh 的超越点|
|---|---|---|---|---|
|动作空间|离线一次性 action discovery，环境重、包冲突、工具参差|自有工具闭源|绑定自有工具/硬件，多不开放|**持续自动发现 \+ MCP 标准化 \+ 成功率画像 \+ 显式标注缺失**|
|拓扑|单主 agent，交叉校验弱|6 agent 全程演化，贵且闭源|固定流水线为主|**层级骨架 \+ 按复杂度动态组队 \+ 局部辩论，质量与成本平衡**|
|可靠性|主 agent 内 self\-criticism|内部 Reflection（自评），官方承认幻觉风险|靠人事后专家审|**组织独立验证域 \+ 证据接地硬门 \+ 科学契约 \+ 干净复跑**|
|记忆|无跨会话长期记忆|仅任务内假设种群|平台内部、不随用户积累|**情景/语义/程序三类记忆 \+ KG\-向量混合 \+ 跨会话团队沉淀**|
|知识时效|静态数据湖/Know\-How|依赖 Gemini 时效|依赖各自更新|**文献自动追踪 \+ 增量 KG \+ 版本/过期/撤稿标红**|
|可复现|轨迹导 PDF，环境重|黑箱|黑箱/绑定平台|**四锁一轨迹 \+ Nextflow 确定性执行 \+ 一键可复现包**|
|湿实验|无|无（靠合作方验证）|晶泰/PrimeGen 强但闭源绑硬件|**开放 Lab\-Driver 抽象 \+ 数字孪生 \+ 主动学习 \+ 符号化安全约束**|
|自我进化|R0 模型 RL（单点）|假设演化非能力进化|未见公开机制|**技能/工具/模型/团队四层进化，外部进化优先、可回滚**|
|模型策略|多后端但默认绑 Claude|仅 Gemini|自研基座为主、弹性弱|**三级模型池 \+ 密级驱动路由 \+ 国产/本地可全切 \+ 轨迹训小模型**|
|评测|自带静态 Eval1|专家主观盲评|缺独立可验证评测|**任务/轨迹/产出三层 \+ 对接全套公开 benchmark \+ 科学沙盒**|
|合规部署|可本地但偏研究、无国内合规模块|不可用|私有化但封闭|**数据分级/HGR/数安法内生 \+ 三种部署形态 \+ 行为审计**|
|开放性|Apache\-2\.0 开源|闭源|多数 BD/授权、不可注册|**MCP 双向开放、技能/流程可社区共建、可私有化可审计**|

## 三类方案短板与 BioMesh 六根支柱

现有开源方案（以 Biomni 为代表）**赢在覆盖面却输在记忆、可复现与自验证**；闭源多 agent（co\-scientist）**赢在假设质量却输在成本、黑箱与不可得**；国内产业平台**赢在湿实验闭环却输在封闭、绑定硬件与不可独立验证**。BioMesh 用六根支柱同时补位：

1. **持续生长的统一动作空间**——持续 action discovery \+ MCP 注册中心 \+ 工具画像，破解工具碎片化；

2. **独立验证的双环结构**——规划/执行解耦、组织独立验证域、证据接地硬门，破解幻觉与错误传播；

3. **三类混合长期记忆**——情景/语义/程序记忆 \+ KG\-向量混合层 \+ 跨会话团队沉淀，抢占全行业空白；

4. **确定性工作流底座**——LLM 画 DAG、Nextflow/Snakemake 确定性执行、四锁一轨迹，破解不可复现；

5. **开放的干湿闭环**——Lab\-Driver 设备抽象 \+ 数字孪生 \+ 主动学习 \+ 符号化安全约束，湿实验不绑死自有硬件；

6. **内生的合规治理**——数据分级驱动模型路由、全私有化部署、HGR/数安法合规、全链路审计与双重用途护栏。

**一句话结论**：BioMesh 做到能力可增长、结论可信赖、计算可复现、过程可审计、部署可合规、生态可共建——这正是当前三类现有方案都无法同时满足的六个维度。

# 参考文献与来源

本章汇总调研中实际访问/检索到的全部来源 URL 与 69 篇论文 ID。GitHub 数据为 2026\-09\-08 API 实测；所有 arXiv ID/DOI 均经标题\-作者\-日期三级核验。

## 国外方案来源 URL

### Biomni

- Science 正式论文：https://www\.science\.org/doi/10\.1126/science\.adz4351 ；补充材料：https://www\.science\.org/doi/suppl/10\.1126/science\.adz4351/suppl\_file/science\.adz4351\_sm\.v2\.pdf

- bioRxiv/PubMed 预印本：https://pubmed\.ncbi\.nlm\.nih\.gov/40501924/ ；论文 PDF：https://biomni\.stanford\.edu/paper\.pdf

- GitHub：https://github\.com/snap\-stanford/Biomni/ ；架构细节：https://github\.com/snap\-stanford/Biomni/blob/main/DETAILS\.md ；线上平台：https://biomni\.stanford\.edu ；R0 技术报告：https://biomni\.stanford\.edu/blog/biomni\-r0\-technical\-report

- Stanford 新闻：https://news\.stanford\.edu/stories/2026/07/biomni\-ai\-powered\-biomedical\-co\-scientist ；AACR 报道：https://www\.aacr\.org/blog/2026/06/18/eye\-on\-ai\-agentic\-ai\-brings\-bots\-to\-the\-bench/

### 化学/实验闭环与通用底座

- BioPlanner：https://arxiv\.org/abs/2310\.10632 ；https://github\.com/bioplanner/bioplanner

- ChemCrow：https://arxiv\.org/pdf/2304\.05376\.pdf ；https://pmc\.ncbi\.nlm\.nih\.gov/articles/PMC11116106/ ；https://github\.com/ur\-whitelab/chemcrow\-public ；实验数据 https://github\.com/ur\-whitelab/chemcrow\-runs

- MLAgentBench：https://arxiv\.org/pdf/2310\.03302 ；https://proceedings\.mlr\.press/v235/huang24y\.html ；https://github\.com/snap\-stanford/MLAgentBench/

- Coscientist（CMU）：https://pubmed\.ncbi\.nlm\.nih\.gov/38123806/ ；https://pmc\.ncbi\.nlm\.nih\.gov/articles/PMC10733136/ ；https://www\.cmu\.edu/mcs/news\-events/2023/1220\_ai\-coscientist\-automates\-discovery\.html ；https://github\.com/gomesgroup/coscientist

- Google co\-scientist：https://arxiv\.org/abs/2502\.18864 ；白皮书 PDF https://storage\.googleapis\.com/coscientist\_paper/ai\_coscientist\.pdf ；DeepMind 博客 https://deepmind\.google/blog/co\-scientist\-a\-multi\-agent\-ai\-partner\-to\-accelerate\-research/ ；验证瓶颈长文 https://deepmind\.google/public\-policy/conjecture\-machines\-ai\-agents\-and\-the\-new\-validation\-bottleneck\-in\-science/

- SWE\-agent：https://github\.com/SWE\-agent/SWE\-agent ；https://swe\-agent\.com/latest/ ；OpenHands：https://arxiv\.org/html/2407\.16741v3 ；https://github\.com/All\-Hands\-AI/OpenHands ；AutoGen：https://github\.com/microsoft/autogen

- ScienceAgentBench：https://arxiv\.org/pdf/2410\.05080v1\.pdf ；https://github\.com/OSU\-NLP\-Group/ScienceAgentBench/ ；SWE\-bench Science（复旦）：https://arxiv\.org/pdf/2608\.19799 ；https://github\.com/OpenMOSS/SWE\-bench\-Science

### 单细胞与 FutureHouse 生态

- CellVoyager：https://github\.com/zou\-group/CellVoyager ；https://neuroscience\.stanford\.edu/publications/cellvoyager\-ai\-compbio\-agent\-generates\-new\-insights\-autonomously\-analyzing\-biological\-data

- CellForge/scAgents：https://github\.com/gersteinlab/CellForge/ ；https://arxiv\.org/pdf/2508\.02276v2 ；workshop 版 https://openreview\.net/pdf/6d301309c5bd61fc08973d9a68bec30191eba8fa\.pdf

- CellTypeAgent：https://pmc\.ncbi\.nlm\.nih\.gov/articles/PMC12133089/ ；SCassist：https://pmc\.ncbi\.nlm\.nih\.gov/articles/PMC12341677/ ；scBench：https://arxiv\.org/html/2602\.09063v1 ；https://github\.com/latchbio/scbench

- PaperQA2：https://github\.com/Future\-House/paper\-qa ；https://arxiv\.org/html/2409\.13740v1 ；原始 PaperQA PDF：https://storage\.googleapis\.com/fh\-public/paperqa/PaperQA\_\_Retrieval\_Augmented\_Generative\_Agent\_for\_Scientific\_Research\.pdf

- Aviary：https://www\.futurehouse\.org/research\-announcements/aviary ；https://github\.com/Future\-House/aviary ；ldp：https://github\.com/Future\-House/ldp

- BixBench：https://arxiv\.org/pdf/2503\.00096 ；https://github\.com/FUture\-House/BixBench ；公告 https://www\.futurehouse\.org/research\-announcements/bixbench ；BixBench3：https://arxiv\.org/html/2608\.25286v1

### Sakana、临床谱系与其他项目

- Sakana v1：https://github\.com/SakanaAI/AI\-Scientist ；v2：https://github\.com/SakanaAI/AI\-Scientist\-v2 ；https://arxiv\.org/pdf/2504\.08066 ；Nature 博客 https://sakana\.ai/ai\-scientist\-nature/ ；批评论文 https://arxiv\.org/pdf/2502\.14297 ；独立复现 https://isg\.beel\.org/wp\-content/uploads/2025/07/AI\-Scientist\-in\-Practice\-Reproducing\-and\-Evaluating\-Autonomous\.pdf

- AMIE：https://pmc\.ncbi\.nlm\.nih\.gov/articles/PMC12158756/ ；多模态扩展 https://arxiv\.org/html/2505\.04653v1 ；慢病管理 https://blog\.google/innovation\-and\-ai/models\-and\-research/google\-research/amie\-for\-disease\-management\-in\-nature/ ；Google 医疗 AI 总览 https://blog\.google/innovation\-and\-ai/technology/health/google\-research\-healthcare\-ai/ ；MedLM 模型卡 https://cloud\.google\.com/vertex\-ai/generative\-ai/docs/medlm/MedLM\-model\-card\.pdf

- SciAgents：https://arxiv\.org/pdf/2409\.05556v1 ；https://pmc\.ncbi\.nlm\.nih\.gov/articles/PMC12138853/ ；https://github\.com/lamm\-mit/SciAgentsDiscovery ；https://news\.mit\.edu/2024/need\-research\-hypothesis\-ask\-ai\-1219 ；DrugAgent：https://pmc\.ncbi\.nlm\.nih\.gov/articles/PMC12036430/

- BioDiscoveryAgent：https://arxiv\.org/pdf/2405\.17631v1 ；https://github\.com/snap\-stanford/BioDiscoveryAgent

- GeneAgent：https://pmc\.ncbi\.nlm\.nih\.gov/articles/PMC12328209/ ；https://www\.nih\.gov/news\-events/news\-releases/nih\-researchers\-develop\-ai\-agent\-improves\-accuracy\-gene\-set\-analysis\-leveraging\-expert\-curated\-databases ；https://github\.com/ncbi\-nlp/GeneAgent

- ChatNT/NT：https://github\.com/instadeepai/nucleotide\-transformer ；SpatialAgent：https://github\.com/Genentech/SpatialAgent

- ProteinMCP：https://pubmed\.ncbi\.nlm\.nih\.gov/41877581/ ；https://onlinelibrary\.wiley\.com/doi/10\.1002/pro\.70547 ；Agent Rosetta：https://arxiv\.org/html/2603\.15952v1 ；BioProAgent：https://arxiv\.org/html/2603\.00876v2 ；Agentic Lab：https://pmc\.ncbi\.nlm\.nih\.gov/articles/PMC12642585/ ；iBioFAB：https://pmc\.ncbi\.nlm\.nih\.gov/articles/PMC12215622/ ；PerTurboAgent：https://proceedings\.mlr\.press/v311/hao25b\.html ；BioAgent Bench：https://arxiv\.org/html/2601\.21800v3

- 综述：agentic bioinformatics（Brief Bioinform 2025）https://academic\.oup\.com/bib/article/26/5/bbaf505/8266996 ；LLM agents for biological intelligence（2026）https://academic\.oup\.com/bib/article/27/2/bbag110/8540361

## 国内平台来源 URL

### AI 制药 / AI4S 公司

- 百图生科：https://www\.biomap\.com/product ；https://www\.biomap\.com/company ；https://www\.biomap\.com/en/ ；发布会 https://m\.huodongxing\.com/event/5803064960900 ；http://m\.toutiao\.com/group/7498942195811090955/ ；https://ai\-watch\.jp/cs/53376/

- 晶泰科技：https://www\.xtalpi\.com/ ；https://www\.xtalpi\.com/about/ ；2025 年报 https://ir\.xtalpi\.com/media/l52bqs0b/2025\-annual\-report\_c\.pdf ；全年业绩 https://en\.prnasia\.com/releases/apac/xtalpi\-holdings\-announces\-full\-year\-2025\-annual\-results\-526747\.shtml ；界面解读 https://www\.jiemian\.com/article/14173504\.html ；技术 feed https://www\.xtalpi\.com/feed/ ；投资者材料 https://ir\.xtalpi\.com/media/u0gcv5md/2025\-annual\-investor\-pre\-cn\-final\-1\.pdf

- 剂泰科技：https://www\.metistechbio\.com/about\.html ；https://www\.metistechbio\.com/jsyyf\.html ；https://www\.metistechbio\.com/qyxw/149\.html ；https://metistechbio\.com/qyxw/283\.html ；https://www\.metispharma\.com/qyxw/142\.html ；北京市科委转载 https://kw\.beijing\.gov\.cn/xwdt/kcyx/xwdtkjqy/202509/t20250918\_4204758\.html ；https://stcn\.com/article/detail/3765144\.html ；上市报道 https://finance\.sina\.com\.cn/roll/2026\-05\-13/doc\-inhxtzpf7485129\.shtml

- 深势科技：https://www\.dp\.tech/ ；https://www\.dp\.tech/product/hermite ；SciMaster 新华网 https://www\.news\.cn/tech/20250727/251358b6d3c3404eb17f7d614c68fa54/c\.html ；入口 https://scimaster\.bohrium\.com/ ；Hermite Agent 化招聘 JD https://dptechnology\.jobs\.feishu\.cn/index/m/position/detail/7623354558613424426 ；C 轮 https://view\.inews\.qq\.com/a/20251224A04ZMV00 ；科学空间 https://www\.firecat\-web\.com/daily\-news/14573

- 英矽智能：2025 年报 https://www1\.hkexnews\.hk/listedco/listconews/sehk/2026/0428/2026042803626\_c\.pdf ；业绩公告 https://www1\.hkexnews\.hk/listedco/listconews/sehk/2026/0329/2026032900703\.pdf ；Agentic 分析 https://intuitionlabs\.ai/articles/insilico\-pharma\-ai\-drug\-discovery ；OpenClaw https://www\.shkjdw\.gov\.cn/c/2026\-03\-12/534206\.shtml ；https://eu\.36kr\.com/zh/p/3883574363978627

- 望石智慧：https://www\.stonewise\.cn/243\.html ；https://www\.stonewise\.cn/241\.html ；https://www\.stonewise\.cn/143\.html ；创始人访谈 http://news\.qq\.com/rain/a/20260331A066DH00 ；http://m\.toutiao\.com/group/7664790861867156022/ ；http://caijing\.chinadaily\.com\.cn/a/202605/27/WS6a165746a310942cc49ae79e\.html

- 水木分子：https://air\.tsinghua\.edu\.cn/yjhzdw/smfz\.htm ；https://air\.tsinghua\.edu\.cn/info/1007/2093\.htm ；https://air\.tsinghua\.edu\.cn/info/1007/2393\.htm ；OpenBioMed Skills https://www\.163\.com/tech/article/KPF2J99T00099504\.html ；智能体战略 http://www\.biome\-expo\.com/news2\.asp?id=2192 ；https://www\.vbdata\.cn/1519074051

- Bota Bio：https://bota\.bio/bota\-launches\-saion\-ai\-physical\-ai\-platform\-for\-biomanufacturing/ ；https://www\.prnewswire\.com/il/news\-releases/bota\-launches\-saion\-ai\-\-physical\-ai\-platform\-for\-biomanufacturing\-302710125\.html ；衍进科技 https://www\.qxzh\.zj\.cn/art/2025/9/19/art\_1228998548\_58935445\.html ；https://xsrb\.xsnet\.cn/epaper/h5/html5/2025\-07/01/content\_79497\_18667991\.htm

- 星亢原：https://www\.neoxbio\.com/platform\-technology\.html ；https://neoxbio\.com/about\-us\.html ；https://m\.marsbit\.co/newsdetail/20260811120808307131\.html ；燧坤智能：https://m\.qcc\.com/firm/3af78085864d1165618c78f2f08b0058\.html ；https://www\.vbdata\.cn/companyDetail/773e8c9a9b6f661e0e95cd27f56994f1 ；未知君：https://www\.xbiome\.com/press\-releases/156 ；http://m\.toutiao\.com/group/7574704955429224960/

### 科技大厂

- 华为云 AI4S：https://www\.huaweicloud\.com/product/eihealth ；版本动态 https://support\.huaweicloud\.com/wtsnew\-eihealth/index\.html ；用户指南 https://docs\.hcsoecology\.huaweicloud\.com/zh\-cn/eihealth/doc/download/pdf/eihealth\-usermanual\.pdf ；生态案例 https://m\.tech\.china\.com/redian/2025/0411/042025\_1659541\.html

- 百度：https://github\.com/PaddlePaddle/PaddleHelix/blob/dev/README\_cn\.md ；https://www\.geekpark\.net/news/345354 ；http://www\.chinahightech\.com/qiye/2025\-07/18/content\_372103\.html ；https://arxiv\.org/html/2505\.21873v1 ；文心健康管家 http://www\.news\.cn/info/20251218/e356ec58bb554a6c90a1eaedbe1cc818/c\.html ；https://www\.vbdata\.cn/linkDetail/965

- 阿里：达摩灵枢 http://finance\.people\.com\.cn/n1/2026/0717/c1004\-40762639\.html ；https://www\.donews\.com/news/detail/4/6635884\.html ；灵枢细胞 http://zjrb\.zjol\.com\.cn/html/2026\-06/10/content\_3909257\.htm ；https://www\.alphaxiv\.org/zh/overview/2603\.25240v1 ；医朵云 http://www\.cnstock\.com/commonDetail/575066 ；微医 https://m\.chinanews\.com/wap/detail/chs/zw/10434597\.shtml

- 腾讯：https://healthcare\.tencent\.com/production/74 ；https://healthcare\.tencent\.com/ ；https://jarvislab\.tencent\.com/ ；https://healthcare\.tencent\.com/news/1645 ；http://m\.toutiao\.com/group/7551757333437661735/

- 字节：小荷 AI 医生 https://www\.cbnweek\.com/article\_detail/33254 ；豆包/HiAgent http://www\.news\.cn/tech/20250419/2d74f0f460da437fb05ceed25ff9a17d/c\.html ；行业案例 http://finance\.ce\.cn/home/jrzq/dc/202505/t20250515\_2185553\.shtml ；http://hy\.stock\.cnfol\.com/dianzixinxijishu/20250708/31448992\.shtml

### 医疗/测序组学与通用平台生态案例

- 医渡科技：http://www\.1ducloud\.com/solution\.html ；https://www\.yidutech\.com/news\-detail\.html?id=318 ；http://www\.cn\-witmed\.com/list/8/20520\.html ；http://jjckb\.xinhuanet\.com/20251009/29e10373d5284f3a82b42accf04e678c/c\.html ；https://www\.vbdata\.cn/1519028112

- 华大智造：https://www\.mgi\-tech\.com/mgi\-news/1090\.html ；http://paper\.cnstock\.com/html/2026\-04/25/content\_2205670\.htm ；上交所公告 https://static\.sse\.com\.cn/disclosure/listedinfo/announcement/c/new/2026\-04\-25/688114\_20260425\_S4F8\.pdf

- 华大基因：https://www\.genomics\.cn/news/info\_itemid\_7346\.html ；https://static\.nfnews\.com/content/202509/09/c11707284\.html ；https://caifuhao\.eastmoney\.com/news/20251030204505659357110 ；https://www\.tmtpost\.com/7818158\.html

- 生态案例：中康×扣子 https://m\.ageclub\.net/article\-detail/9549 ；https://yrd\.huanqiu\.com/article/4Rv3XX1zOLI ；尘肺病智能体 https://www\.xinyixue\.cn/cn/article/doi/10\.12464/j\.issn\.0253\-9802\.2025\-0421 ；循证护理 https://www\.ebiotrade\.com/newsf/2025\-9/20250920083615419\.htm ；CellResDB\-Robot https://pmc\.ncbi\.nlm\.nih\.gov/articles/PMC12264041/ ；https://pdf\.hanspub\.org/ns\_2252037\.pdf ；医朵云 http://m\.toutiao\.com/group/7567246471067435529/ ；腾讯 ADP https://developer\.cloud\.tencent\.cn/article/2654240 ；https://juejin\.cn/post/7671474795013734409

## 69 篇论文 ID 总表（均经独立核验）

arXiv 链接格式为 https://arxiv\.org/abs/\<ID\>；DOI 链接格式为 https://doi\.org/\<DOI\>。

|\#|简称|年份|ID / DOI|
|---|---|---|---|
|P01|LLM\-Based Agents Survey|2023|arXiv:2309\.07864|
|P02|Agentic AI for Scientific Discovery|2025|arXiv:2503\.08979|
|P03|LLM Agents in Medicine \(Baymax\)|2025|arXiv:2502\.11211（ACL 2025）|
|P04|LLM4Cell|2025|arXiv:2510\.07793|
|P05|Biomni|2026|DOI:10\.1126/science\.adz4351；预印本 bioRxiv 2025\.05\.30\.656746|
|P06|AgentVerse|2023|arXiv:2308\.10848|
|P07|SciAgents|2024|arXiv:2409\.05556（Adv\. Mater\. 2024\-12）|
|P08|BioAgents|2025|arXiv:2501\.06314|
|P09|AutoScientists|2026|arXiv:2605\.28655|
|P10|ChemCrow|2023/2024|arXiv:2304\.05376（Nat Mach Intell 2024）|
|P11|BioCoder|2023|arXiv:2308\.16458（NeurIPS 2023 D\&B）|
|P12|GeneAgent|2024/2025|arXiv:2405\.16205（Nat Methods 2025\-08）|
|P13|PaperQA2|2024|arXiv:2409\.13740|
|P14|OpenScholar|2024|arXiv:2411\.14199|
|P15|The AI Scientist v1|2024|arXiv:2408\.06292|
|P16|The AI Scientist\-v2|2025|arXiv:2504\.08066|
|P17|Google Co\-Scientist|2025|arXiv:2502\.18864（Nature 2026\-05）|
|P18|ResearchAgent|2024|arXiv:2404\.07738（ICLR 2024）|
|P19|Agent Laboratory|2025|arXiv:2501\.04227|
|P20|PiFlow|2025|arXiv:2505\.15047|
|P21|CellAgent|2024|arXiv:2407\.09811|
|P22|GenoMAS|2025|arXiv:2507\.21035|
|P23|K\-Dense Analyst|2025|arXiv:2508\.07043|
|P24|CellTypeAgent|2025|arXiv:2505\.08844|
|P25|HypoGeneAgent|2025|arXiv:2509\.09740|
|P26|Benchmarking LLM Agents for Single\-cell Omics|2025|arXiv:2508\.13201|
|P27|DrugAgent|2024|arXiv:2411\.15692（PMC12036430）|
|P28|DrugPilot|2025|arXiv:2505\.13940|
|P29|RAG\-Enhanced Collaborative Agents for Drug Discovery|2025|arXiv:2502\.17506|
|P30|LLM Agent Swarm for Drug Discovery|2025|arXiv:2504\.17967|
|P31|Agent Rosetta|2026|arXiv:2603\.15952|
|P32|ChatDRex|2025|arXiv:2511\.21438|
|P33|Reflexion|2023|arXiv:2303\.11366（NeurIPS 2023）|
|P34|Self\-Refine|2023|arXiv:2303\.17651（NeurIPS 2023）|
|P35|EvoAgent|2024|arXiv:2406\.14228|
|P36|Survey of Self\-Evolving Agents|2025|arXiv:2507\.21046|
|P37|SpaCellAgent|2026|arXiv:2607\.07467|
|P38|ScienceAgentBench|2024|arXiv:2410\.05080（ICLR 2025）|
|P39|MLE\-bench|2024|arXiv:2410\.07095|
|P40|LAB\-Bench / LABBench2|2024/2026|arXiv:2407\.10362 / arXiv:2604\.09554|
|P41|BixBench|2025|arXiv:2503\.00096（研究级 BixBench3：arXiv:2608\.25286）|
|P42|DiscoveryBench|2024|arXiv:2407\.01725|
|P43|RE\-Bench|2024|arXiv:2411\.15114|
|P44|MedAgentBench|2025|arXiv:2501\.14654|
|P45|HeurekaBench|2026|arXiv:2601\.01678|
|P46|Science Sandboxes|2026|arXiv:2608\.30165|
|P47|Coscientist（CMU）|2023|DOI:10\.1038/s41586\-023\-06792\-0（Nature 624）|
|P48|A\-Lab|2023|DOI:10\.1038/s41586\-023\-06734\-w（Nature 624）|
|P49|BacterAI|2024|DOI:10\.1038/s41564\-023\-01376\-0（Nat Microbiol 8）|
|P50|CRISPR\-GPT|2024|arXiv:2404\.18021|
|P51|AILA 自主显微镜|2024/2025|arXiv:2501\.10385|
|P52|UniLabOS|2025|arXiv:2512\.21766|
|P53|BioPlanner|2023|arXiv:2310\.10632（EMNLP 2023）|
|P54|From Prompt to Pipeline|2025|arXiv:2507\.20122|
|P55|MCP\-Native Graph Planning Agent|2026|arXiv:2606\.04494|
|P56|HypoAgent|2026|arXiv:2605\.31370|
|P57|GRASP 系统药理学 agent|2025|arXiv:2512\.05502|
|P58|AgentCo\-op|2026|arXiv:2605\.20425|
|P59|MedAgents|2023/2024|arXiv:2311\.10537（ACL 2024 Findings）|
|P60|MDAgents|2024|arXiv:2404\.15155（NeurIPS 2024）|
|P61|Agent Hospital|2024|arXiv:2405\.02957|
|P62|AgentClinic|2024|arXiv:2405\.07960|
|P63|MedAgent\-Pro|2025|arXiv:2503\.18968|
|P64|Evo\-MedAgent|2026|arXiv:2604\.14475|
|P65|MemGPT|2023|arXiv:2310\.08560|
|P66|LLM Agent 记忆机制综述|2024|arXiv:2404\.13501|
|P67|A\-MEM|2025|arXiv:2502\.12110|
|P68|Mem0|2025|arXiv:2504\.19413|
|P69|Scientific Agent Skills|2026|arXiv:2609\.00065|

—— 文档结束 · 事实基准日 2026\-09\-08 / 架构基准日 2026\-09\-09 · BioMesh 架构设计 ——

> （注：部分内容可能由 AI 生成）
