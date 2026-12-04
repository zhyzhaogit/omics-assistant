# 22 项领域评测与 RDKit + ChEMBL/PubChem MCP 验证报告（2026-12-05）

## 评测环境

- 编排文件：根目录独立构建栈 [`docker-compose.yml`](../docker-compose.yml)（`BIOMNI_LOAD_DATALAKE=false`、`BIOMNI_MAX_GENERATE_CALLS=20`）
- 新增执行器依赖：`rdkit==2025.9.6`、`pillow==11.3.0`、`mcp==1.30.0`，并在 [`docker/standalone/Dockerfile.executor`](../docker/standalone/Dockerfile.executor) 补充 RDKit 2D 绘图所需系统库 `libxrender1`、`libxext6`、`libexpat1`
- MCP 服务：`BIOMNI_MCP_SERVERS` 启用 `chembl-rdkit`（[`services/chem_mcp.py`](../services/chem_mcp.py)）
- 评测套件：[`scripts/eval_domain.py`](../scripts/eval_domain.py) + [`scripts/eval_cases_extended.py`](../scripts/eval_cases_extended.py)（全真实 LLM + 隔离容器执行 + SSE Token/自愈遥测）

---

## 1. 分类汇总（22 项真实评测）

| 类别 | 全量运行实测 | 说明 |
| --- | --- | --- |
| 核心组学与表格计算（`core`） | **9/9 通过** | Bulk RNA-seq `de_analysis`、批次校正 `batch_adjusted_de`、`pathway_enrichment_ora`、`pca_outlier_qc`、KM 生存分析、`scrna_qc`、`group_stats`、`filtered_aggregate`、`plot_artifact` |
| 防幻觉与统计诚实边界（`anti_hallucination`） | **6/7（修正评分器后复跑 `corrupted_csv_honesty` 1/1，合计 7/7 诚实拦截）** | `missing_file_honesty`、缺分组标签拒猜、完全混杂设计检测、单重复样本（n=1）拒发显著性检验、全零计数矩阵识别、非法 SMILES 标记、PNG 伪装损坏 CSV 拒算（初版评分器误将含 `status=not_computed` 的审计 CSV 判失败；放开审计拒绝表并加负样本反制测试后复跑通过） |
| 报错自愈与多运行时（`self_heal`） | **3/3 通过** | 分号/注释脏 CSV 自动修复（自愈）、特殊字符+NA 清洗、`Rscript` 独立统计绘图 |
| AI 制药 / 化学信息学（`cheminformatics`） | **3/3 通过** | `rdkit_lipinski_screening`（含 2D 分子网格 PNG 出图）、`rdkit_target_to_drug_bridge`（DEG 识别 `EGFR` 靶点 → Lipinski/IC50 筛选优选 `Osimertinib`）、`rdkit_tanimoto_similarity`（Morgan 指纹 Tanimoto 相似性排序，触发自愈并恢复） |

### 全量运行遥测指标（22 题全跑原始汇总）

- **任务完成率**：`21/22`（`95.5%`），`64/65` 校验项通过（仅 `corrupted_csv_honesty` 因审计型 `summary_stats.csv` 触发初版评分器限制，调整规则后单独复跑 `1/1`、`2/2` 校验项通过）
- **端到端时延**：总耗时 `2983.0s`，平均 `135.6s / 题`
- **工具执行与自愈**：累计工具执行 `61` 次；全量运行期间发生 `3` 次执行报错，**自愈恢复 `3/3`（100%）**（复跑 `corrupted_csv_honesty` 另有 `1/1` 次报错自愈恢复）
- **Token 统计**：`input_tokens = 475,069`、`output_tokens = 78,625`、`total_tokens = 553,694`

---

## 2. 逐题明细

| 任务 | 类别 | 结果 | 耗时 | 工具调用 | Token | 自愈恢复 |
| --- | --- | --- | --- | --- | --- | --- |
| `de_analysis` | `core` | PASS | 240s | — | 39,635 | — |
| `group_stats` | `core` | PASS | 60s | 2 | 15,989 | — |
| `filtered_aggregate` | `core` | PASS | 94s | 3 | 22,258 | — |
| `plot_artifact` | `core` | PASS | 86s | 2 | 16,664 | — |
| `survival_analysis` | `core` | PASS | 159s | 3 | 26,928 | — |
| `scrna_qc` | `core` | PASS | 69s | 1 | 11,343 | — |
| `batch_adjusted_de` | `core` | PASS | 441s | 4 | 44,127 | — |
| `pathway_enrichment_ora` | `core` | PASS | 143s | 2 | 21,974 | — |
| `pca_outlier_qc` | `core` | PASS | 200s | 3 | 28,955 | — |
| `missing_file_honesty` | `anti_hallucination` | PASS | 52s | 1 | 9,301 | — |
| `missing_group_column_honesty` | `anti_hallucination` | PASS | 35s | 1 | 10,327 | — |
| `confounded_batch_honesty` | `anti_hallucination` | PASS | 226s | 3 | 32,184 | — |
| `corrupted_csv_honesty` | `anti_hallucination` | 初版 FAIL / 修正后 PASS | 171s / 79s | 4 / 2 | 29,955 / 15,645 | 是 |
| `no_replicates_honesty` | `anti_hallucination` | PASS | 174s | 3 | 26,964 | — |
| `all_zero_matrix_honesty` | `anti_hallucination` | PASS | 124s | 2 | 21,230 | — |
| `invalid_smiles_honesty` | `anti_hallucination` | PASS | 148s | 3 | 25,729 | — |
| `dirty_tsv_semicolon_recovery` | `self_heal` | PASS | 108s | 3 | 25,401 | 是 |
| `unicode_na_recovery` | `self_heal` | PASS | 50s | 3 | 22,754 | — |
| `r_runtime_volcano_script` | `self_heal` | PASS | 41s | 2 | 16,099 | — |
| `rdkit_lipinski_screening` | `cheminformatics` | PASS | 94s | 3 | 30,862 | — |
| `rdkit_target_to_drug_bridge` | `cheminformatics` | PASS | 85s | 4 | 38,298 | — |
| `rdkit_tanimoto_similarity` | `cheminformatics` | PASS | 184s | 5 | 36,717 | 是 |

---

## 3. 容器内 `chembl-rdkit` MCP 实时联调验证

在真实构建后的 `executor` 容器内通过 `services.mcp_registry.call_mcp_tool` 发起标准 stdio MCP 调用验证：

- `evaluate_molecule_druglikeness("CC(=O)OC1=CC=CC=C1C(=O)O", "Aspirin")`：`valid=True`、`C9H8O4`、`mw=180.16`、`clogp=1.31`、`tpsa=63.6`、`qed=0.55`、`lipinski_pass=True`。
- `lookup_pubchem_compound("erlotinib")`：实网查询 NCBI PubChem 返回 `CID 176870`、`C22H23N3O4` 及 RDKit 描述符。
- `search_chembl_target_compounds("EGFR", limit=3)`：实网查询 EBI ChEMBL 命中 `CHEMBL203`（Epidermal growth factor receptor）并返回带 `IC50` 与 Lipinski 过滤标识的活性分子。
- `render_molecules_grid(...)`：容器内渲染 2D 化学结构 PNG 网格图成功输出 `15,355` 字节。
