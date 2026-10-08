# 公开真实数据与交付验收 — 2026-10-08 至 09

## 范围与结论

本轮沿用真实配置模型，通过 Chrome 实际操作 React 页面，执行链为
Web → Fusion → A1 → Executor。不是假 Runtime、合成数据或录制回答。
只启动独立开发 Compose 项目 `biomni-next-real-20261008`，账号、数据库、
工作区和浏览器 profile 隔离于被 Git 忽略的 `.runtime/real-acceptance-20261008/`。
没有启动生产 portable/legacy 栈、改变模型配置或推送远端。

**结论：两个小规模真实数据场景的科学结果和可复现交付通过。**
这不等于所有组学、全自动科研门禁或生产多租户安全已通过。

## 数据来源与预声明边界

| 数据 | 来源、设计与允许结论 |
| --- | --- |
| RNA-seq | Bioconductor airway 1.32.0 / [GSE52778](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE52778)，[Himes et al. 2014](https://doi.org/10.1371/journal.pone.0099625)；4 个供体配对 untreated / 1 µM dexamethasone 18 h，共 8 样本；必须阻断 donor |
| RNA 子集 | 在分析前，按全部 8 样本原始计数总和从 63,677 基因选择最高 2,000 个，同分按 Ensembl ID；不使用效应或 p 值选择；FDR 只针对该子集 |
| 代谢组 | [Workbench ST000001 / AN000001](https://www.metabolomicsworkbench.org/data/DRCCMetadata.php?Mode=Study&StudyID=ST000001)，官方 summary CC BY 4.0；拟南芥 GC-TOF/EI positive peak-height；全部 102 特征 × 24 样本保留 |
| 代谢组设计 | 两基因型 × 两 wounding 条件，每组合 6 个报告样本；独立生物单位及归一化状态未充分确认。仅在 Ws 内比较 Wounded / Control，允许描述性均值、FC、log2FC，不允许 p/FDR、显著性或因果结论 |

原始下载只读；模型只收到矩阵、必要元数据和用户式需求，没有收到独立
参考结果。精确下载哈希、获取/准备命令见
[`scripts/acceptance/`](../scripts/acceptance/README.md)。本地公共数据测试
不构成商业许可结论。

## 实际用户流程

1. 浏览器注册隔离账号，新建并重命名项目。
2. 两个任务均先只上传矩阵和简短需求。智能体真实读取后主动询问分组、
   配对、协变量；未直接编造显著变化。代谢组正确识别峰高而非 RNA counts。
3. 第二轮补充样本元数据、配对/基因型事实和允许的推断边界，再实际执行。
4. 下载 CSV、图、脚本；下载 SHA-256 与归档记录一致。CSV 预览有截断提示，
   图可在页面预览；上传后发送按钮正常。
5. RNA 后续追加独立 `RESULTS_USAGE.md`，不重算原统计。刷新后最新计划
   4/4，两个历史运行默认折叠；旧 8 个待办及 11 个归档条目保持原样/哈希。
   切换任务没有另一任务的陈旧结果，`.scratch` 无残留交付。

## 科学与复现证据

### RNA：PASS

- 实际使用 PyDESeq2、`~ donor_id + dexamethasone`，treated-minus-untreated；
  设计 rank 5，残差自由度 3；标准化计数为 2,000 基因 × 8 样本。
- 2,000 行完整结果：861 个 `padj < 0.05`；再要求 `|log2FC| ≥ 1` 得
  130 个（90 上调、40 下调）。这些是子集结果，不是全转录组结论。
- 独立重算全部 Wald 恒等式、正态尾 p 值及 BH 校正；不调用应用代码或
  PyDESeq2。组别盲 median-ratio 标准化与 donor 内 log-ratio 效应检查：
  Pearson 0.99966、Spearman 0.99899，强效应方向一致率 100%。
- 从冻结 RData 独立重选子集，矩阵/metadata 字节一致。最新交付脚本在新
  目录重跑，统计表、标准化计数、QC 和 PNG 字节一致；summary JSON 仅
  输入调用路径变化，已单独记录。
- 一次 normalized-count layer 名称错误由模型实际报错后自行修正；
  小样本/趋势拟合警告保留并披露，不隐藏为完美分析。

### 代谢组：PASS（描述性）

- 独立核对全部 102 行、Ws 的 12 个目标样本；fatb-ko 混入数为 0。
- 原尺度均值、Wounded/Control FC 和 log2FC 与独立参考一致；参考序列化
  最大绝对差约 `3.33e-7`，不是统计方法差异；没有 p/FDR 列。
- 新目录重跑脚本 exit 0，结果 CSV、样本映射和 PNG 均字节一致；报告
  明确称“报告样本”，披露独立性和预处理状态未确认。

完整事件、截图、下载及冻结哈希留在忽略目录的 `evidence/`、`reference/`。
可复用独立检查器为 `check_rna_results.py`、`check_metabolomics_results.py`，
已通过文档中的现有镜像、只读挂载、无网络命令执行。

## 本轮修复及验证

| 修复 | 回归与 Git 提交 |
| --- | --- |
| session-root `.scratch` 不进入显式/自动交付、清单或快照；双向 symlink 也受限，合法隐藏结果不被黑名单误删 | RED→GREEN，`8ec2e8b` |
| 当前/最近计划与折叠历史分开；显示终态；新运行不覆盖旧状态，pending 不被运行结束自动勾选 | `b378382` |
| 取消测试等待实际执行开始，避免把已接受但未终止的正确 ACK 当失败；不改变产品取消语义 | 重复 10 次及 executor 24 项通过，`50686db` |
| 同一运行、同一 source 的脚本仅展示最新版；旧字节/事件及跨运行结果保留，SSE/刷新同样处理 | RED→GREEN，`117b323` |
| 未映射分组字段不再误报“文件不可读”：未知映射 `NOT_RUN`，明确坏映射独立 HARD_FAIL，真实 CSV 读错仍 FAILED | 14 项门禁测试；真实会话复核 `NOT_RUN`，`31f7d90` |
| 获取/准备和独立科学核对脚本沉淀，不提交数据 | `ca46e8a`、`d9fd623` |

- 最终 Python：**803 passed、3 skipped、1 live deselected**。
- 最终前端：**28 文件、177 项通过**；typecheck、Vite build 通过。
- 修改 Python 的 Ruff、compileall、Git diff-check 通过；独立复审 CLEAR。
- 跳过项为缺 Playwright 及两个可选 Gradio 用例。Chrome 的实际业务测试
  不等于已建立持续浏览器 CI；构建仍有既有大包提示。

## 明确保留的限制

- 澄清对话的设计角色尚未自动绑定到持久科研契约。既有 contract API 可
  明确设置角色，单元测试证明该设计确定性门禁可通过；本次普通用户流程
  未设置这些角色，所以最终门禁必须如实 **NOT_RUN**，不能冒充 PASSED。
- RNA 分析已完成，但模型遗漏两个 TodoWrite 完成更新，历史计划仍为
  2/4；没有用运行终态伪造完成。后续说明任务为 4/4。
- RNA 自由文本存在少量数字转录/舍入偏差（例如 baseMean 3622.44 对
  CSV 的 3622.324…）；以核验过的 CSV 为准，未宣称文字逐值完全一致。
- RNA 图顶端标签有重叠；代谢组脚本文档多列了未使用的 seaborn。
  不影响本轮数值/复现验收，但不是完美交付或跨方法独立研究证明。
- 未测试大型生产数据、多人并发、所有组学、全部审批/安全路径。

## 收尾

临时四服务 Compose 项目及网络已移除，隔离 Chrome 已退出；项目测试
监听和直接进程均已检查，四服务仍 `restart: no`，无关容器未操作。
停机证据：`.runtime/real-acceptance-20261008/evidence/shutdown.json`。
所有改动按主题本地提交，无远端 push；原有 `AGENTS.md` 未修改。
