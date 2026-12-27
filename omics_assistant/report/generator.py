"""Evidence-backed scientific report generation."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from omics_assistant.report.models import ScientificReport, ScientistSignoff


def _as_dict(value: Any) -> dict[str, Any]:
    if hasattr(value, "to_dict"):
        return value.to_dict()
    return dict(value) if isinstance(value, dict) else {}


def _markdown_cell(value: Any, default: str = "未提供") -> str:
    text = str(value).strip() if value not in (None, "") else default
    return text.replace("|", "\\|").replace("\n", " ")


def _report_status(manifest: dict[str, Any], validations: list[dict[str, Any]]) -> str:
    manifest_status = str(manifest.get("validation_status") or "NOT_RUN").upper()
    hard_failure = any(
        not item.get("passed", False)
        and (
            str(item.get("severity", "")).upper() in {"ERROR", "HARD_FAIL", "CRITICAL"}
            or str(_as_dict(item.get("details")).get("status", "")).upper() in {"FAIL", "FAILED"}
        )
        for item in validations
    )
    if hard_failure or manifest_status in {"FAIL", "FAILED"}:
        return "FAILED"
    if manifest_status == "PASSED" and validations and all(item.get("passed", False) for item in validations):
        return "PASSED"
    if manifest_status == "PASSED":
        return "INCOMPLETE"
    return manifest_status if manifest_status in {"PENDING", "WARNING", "NOT_RUN", "UNCHECKED"} else "INCOMPLETE"


def _number(value: Any) -> float | None:
    try:
        if value is None or pd.isna(value):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _format_number(value: Any) -> str:
    number = _number(value)
    return f"{number:.3g}" if number is not None else ""


def _chat_evidence_lines(receipt: dict[str, Any]) -> list[str]:
    lines = ["### 本次聊天的计算依据", ""]
    for label, records in (("登记输入", receipt["inputs"]), ("归档产物", receipt["outputs"])):
        for item in records:
            name = _markdown_cell(Path(item["path"]).name).replace("`", "")
            lines.append(f"- {label} `{name}` · SHA-256 `{item['sha256']}`")
    for call in receipt["calls"]:
        outcome = {True: "成功", False: "失败", None: "缺少完成回执"}[call.get("ok")]
        lines.append(
            f"- 执行 `{call['action_id']}` · {call['language']} · {call.get('environment') or '环境未知'}"
            f" · {outcome} · 代码 SHA-256 `{call['code_sha256']}`"
        )
    for skill in receipt["skills"]:
        version = skill.get("source", {}).get("version")
        label = _markdown_cell(skill["id"]).replace("`", "")
        delivery = {"read": "按需读取", "preload": "预载", "resource": "资源读取"}.get(skill.get("delivery"), "已记录")
        lines.append(f"- 技能（{delivery}） `{label}`" + (f" · 版本 {_markdown_cell(version)}" if version else ""))
    if receipt["missing"]:
        lines.append(f"- 回执缺项 `{', '.join(receipt['missing'])}`")
    lines.append("")
    if receipt.get("method") == "kaplan_meier/v1":
        lines.append(
            "离线复算范围为 Kaplan–Meier（`kaplan_meier/v1`）。按 patient 区分个体，按 group 分组，"
            "以 time_months 为随访月数，event 为 1 表示事件、0 表示右删失。"
            "独立核对各时点风险集、事件数、删失数、生存率及中位生存期。"
            "基线汇总、模型拟合和生成代码均未核验。实际复算状态见卷宗校验结果。"
        )
    else:
        lines.append("当前离线复算器尚未支持该聊天结果。卷宗保留输入引用和代码摘要，未附输入文件。")
    lines.extend(["", "以上记录关联到本次运行。各产物的生成调用尚未逐一核实。", ""])
    return lines


class ScientificReportGenerator:
    """Build a report from recorded evidence without inventing missing results."""

    def generate(
        self,
        session_id: str,
        contract: dict[str, Any] | Any | None = None,
        manifest: dict[str, Any] | None = None,
        validation_results: list[dict[str, Any]] | None = None,
        claims: list[dict[str, Any]] | None = None,
        consensus_metrics: dict[str, Any] | None = None,
        research_brief: dict[str, Any] | None = None,
        critic_review: dict[str, Any] | None = None,
        signoff: ScientistSignoff | dict[str, Any] | None = None,
        de_results: pd.DataFrame | None = None,
        validation_primers: dict[str, Any] | None = None,
        chat_execution: dict[str, Any] | None = None,
    ) -> ScientificReport:
        """Generate a concise, modality-neutral report from supplied records."""
        c_dict = _as_dict(contract)
        m_dict = _as_dict(manifest)
        validations = [_as_dict(item) for item in (validation_results or [])]
        claim_records = [_as_dict(item) for item in (claims or [])]
        metrics = _as_dict(consensus_metrics)
        brief = _as_dict(research_brief)
        critic = _as_dict(critic_review)
        so_obj = (
            signoff
            if isinstance(signoff, ScientistSignoff)
            else (ScientistSignoff(**signoff) if isinstance(signoff, dict) else None)
        )

        question = c_dict.get("primary_question") or "未指定研究问题"
        modality = c_dict.get("modality") or m_dict.get("modality") or "unspecified"
        comparison = c_dict.get("comparison") or "unspecified"
        inference_level = c_dict.get("inference_level") or "exploratory"
        status = _report_status(m_dict, validations)
        now_utc = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
        title = f"Scientific Investigation Report: {question}"

        has_result_table = de_results is not None and not de_results.empty
        chat_outputs = chat_execution.get("outputs", []) if chat_execution else []
        km_chat = chat_execution is not None and chat_execution.get("method") == "kaplan_meier/v1"
        if has_result_table:
            abstract = (
                f"This report records the available {modality} analysis outputs for '{question}'. "
                f"The current deterministic validation status is {status}. Findings below are limited to the supplied "
                "result table, recorded claims, and provenance; absent evidence is not inferred."
            )
        elif chat_outputs:
            scope = "Kaplan–Meier 生存分析" if km_chat else "聊天计算"
            abstract = (
                f"本次{scope}已归档 {len(chat_outputs)} 个产物。数据验证状态为 `{status}`。"
                "计算依据与离线复算范围见第 4 节。"
            )
        else:
            abstract = (
                f"No analysis result table was available for '{question}'. The current deterministic validation status "
                f"is {status}; this report records available inputs and checks without asserting scientific findings."
            )

        if c_dict.get("use_demo_cohort") is True:
            abstract = f"模拟数据（合成演示队列，Synthetic demo cohort, use_demo_cohort=true）。{abstract}"

        lines: list[str] = [
            f"# {title}",
            "",
            f"> **Session ID**: `{session_id}`  ",
            f"> **Generated**: `{now_utc}`  ",
            f"> **Validation status**: `{status}`",
            "",
            "## 摘要 (Abstract)",
            "",
            abstract,
            "",
            "## 1. 研究范围 (Study Scope)",
            "",
            "| 参数 | 已记录值 |",
            "| :--- | :--- |",
            f"| 研究问题 | {_markdown_cell(question)} |",
            f"| 分析模态 | `{_markdown_cell(modality, 'unspecified')}` |",
            f"| 分析对比 | `{_markdown_cell(comparison, 'unspecified')}` |",
            f"| 推断边界 | `{_markdown_cell(inference_level, 'exploratory')}` |",
            "",
            "## 2. 数据与验证 (Data & Validation)",
            "",
        ]

        if modality == "clinical_survival":
            for key in ("time_col", "event_col", "arm_col", "covariates"):
                if key in c_dict:
                    lines.append(f"- **{key}**: `{_markdown_cell(c_dict[key])}`")
            lines.append("")
        if m_dict and km_chat:
            lines.extend(
                [
                    f"- **登记队列样本数**: {m_dict.get('sample_count') or '未确认'}",
                    f"- **分组**: `{_markdown_cell(m_dict.get('groups') or None, '未确认')}`",
                    f"- **数据验证状态**: `{_markdown_cell(m_dict.get('validation_status'), 'NOT_RUN')}`",
                    "",
                ]
            )
        elif m_dict and chat_execution and not m_dict.get("sample_count") and status == "NOT_RUN":
            lines.extend(["本次运行未确认样本数和分组，登记输入见第 4 节。", ""])
        elif m_dict:
            cell_cohort = modality == "single_cell" and c_dict.get("experimental_unit") == "donor"
            count_label = "质控后细胞数" if cell_cohort else "样本数"
            group_label = "各组细胞数" if cell_cohort else "分组"
            lines.extend(
                [
                    f"- **{count_label}**: {m_dict.get('sample_count', 0)}",
                    f"- **特征数**: {m_dict.get('feature_count', 0)}",
                    f"- **{group_label}**: `{_markdown_cell(m_dict.get('groups') or {}, '{}')}`",
                    f"- **数据验证状态**: `{_markdown_cell(m_dict.get('validation_status'), 'NOT_RUN')}`",
                    "",
                ]
            )
        else:
            lines.extend(["未记录数据集清单。", ""])

        if validations:
            lines.extend(
                [
                    "| 检查项 | 状态 | 严重度 | 信息 |",
                    "| :--- | :---: | :---: | :--- |",
                ]
            )
            for item in validations:
                details_status = _as_dict(item.get("details")).get("status")
                item_status = "PASS" if item.get("passed") else (details_status or "FAIL")
                lines.append(
                    f"| `{_markdown_cell(item.get('check_name'), 'unnamed')}` | **{_markdown_cell(item_status)}** "
                    f"| {_markdown_cell(item.get('severity'), 'INFO')} | {_markdown_cell(item.get('message'), '')} |"
                )
            lines.append("")
        else:
            lines.extend(["未执行或未记录确定性验证。", ""])

        lines.extend(["## 3. 分析结果 (Analysis Results)", ""])
        if km_chat:
            lines.extend(["### 已归档的生存统计表", ""])
            for output in chat_outputs:
                name = Path(output["path"]).name
                if name == "km_risk.csv":
                    lines.append("- `km_risk.csv` 记录各组观察时点的风险集、事件数、删失数和生存率。")
                elif name == "km_median_survival.csv":
                    lines.append("- `km_median_survival.csv` 记录各组中位生存期（月），未达到时按约定留空。")
            lines.extend(["", "表中数值待离线复算。", ""])
        if metrics:
            lines.extend(["### 已记录的一致性指标", ""])
            metric_labels = {
                "jaccard_index": "Jaccard index",
                "log2fc_pearson_r": "LogCPM effect Pearson r",
                "direction_conflicts_count": "Direction conflicts",
                "arbitration_status": "Arbitration status",
            }
            for key, label in metric_labels.items():
                if key in metrics:
                    lines.append(f"- **{label}**: `{_markdown_cell(metrics[key], '不适用')}`")
            lines.append("")

        if has_result_table:
            result_frame = de_results
            is_cox = "hazard_ratio" in result_frame.columns
            sort_column = next(
                (
                    name
                    for name in ("padj", "deseq2_padj", "mean_padj", "pvalue", "p_value")
                    if name in result_frame.columns
                ),
                None,
            )
            if sort_column:
                result_frame = result_frame.assign(
                    _sort=pd.to_numeric(result_frame[sort_column], errors="coerce")
                ).sort_values("_sort", na_position="last")
            lines.extend(
                [
                    "### Top reported features",
                    "",
                    "| Covariate | hazard_ratio | Raw P | padj | Status |"
                    if is_cox
                    else "| Feature | Effect size | p-value | Adjusted p | Status |",
                    "| :--- | :---: | :---: | :---: | :--- |",
                ]
            )
            for index, row in result_frame.head(10).iterrows():
                feature = row.get("covariate", row.get("gene", row.get("feature", index)))
                effect = next(
                    (
                        row.get(name)
                        for name in ("hazard_ratio", "mean_logfc", "log2FoldChange", "deseq2_log2fc", "effect_size")
                        if name in row
                    ),
                    None,
                )
                pvalue = next((row.get(name) for name in ("pvalue", "p_value", "p", "Pr(>|z|)") if name in row), None)
                adjusted = next(
                    (row.get(name) for name in ("padj", "deseq2_padj", "edger_fdr", "mean_padj") if name in row), None
                )
                label = row.get("consensus_category", row.get("status", "reported"))
                lines.append(
                    f"| **{_markdown_cell(feature)}** | {_format_number(effect)} "
                    f"| {_format_number(pvalue)} "
                    f"| {_format_number(adjusted)} | {_markdown_cell(label)} |"
                )
            lines.append("")

        if claim_records:
            lines.extend(["### 已记录的科学声明", ""])
            for claim in claim_records:
                lines.append(
                    f"- **{_markdown_cell(claim.get('status'), 'unreviewed')} / "
                    f"{_markdown_cell(claim.get('confidence'), 'unknown')}**: {_markdown_cell(claim.get('statement'), '')}"
                )
            lines.append("")
        elif not has_result_table and not km_chat:
            lines.extend(["当前没有由结果与来源记录支持的科学声明。", ""])

        lines.extend(["## 4. 可复现性与证据 (Reproducibility & Evidence)", ""])
        if chat_execution:
            lines.extend(_chat_evidence_lines(chat_execution))
        provenance_rows = []
        for claim in claim_records:
            provenance = _as_dict(claim.get("provenance"))
            if provenance:
                provenance_rows.append(provenance)
        if provenance_rows:
            for provenance in provenance_rows:
                lines.append(f"- **Execution**: `{_markdown_cell(provenance.get('execution_id'), 'untracked')}`")
                if provenance.get("runner_backend"):
                    lines.append(f"- **Runner**: `{_markdown_cell(provenance['runner_backend'])}`")
                if provenance.get("image_digest"):
                    lines.append(f"- **Image digest**: `{_markdown_cell(provenance['image_digest'])}`")
                if provenance.get("code_hash"):
                    lines.append(f"- **Code hash**: `{_markdown_cell(provenance['code_hash'])}`")
            lines.append("")
        elif not chat_execution:
            lines.extend(["未记录可验证的执行来源信息。", ""])

        citations = brief.get("key_citations") or []
        if citations:
            lines.extend(["### 文献依据", ""])
            for citation_value in citations:
                citation = _as_dict(citation_value)
                title_text = _markdown_cell(citation.get("title"), "Untitled source")
                source_text = _markdown_cell(citation.get("source"), "")
                year_text = _markdown_cell(citation.get("year"), "")
                url = citation.get("url")
                suffix = f" ([link]({url}))" if url else ""
                lines.append(f"- **{title_text}** ({source_text}, {year_text}){suffix}")
            lines.append("")

        if critic:
            lines.extend(
                [
                    "## 5. 科学评议 (Scientific Review)",
                    "",
                    f"- **Verdict**: `{_markdown_cell(critic.get('verdict'), 'UNSPECIFIED')}`",
                    f"- **Summary**: {_markdown_cell(critic.get('summary'), '')}",
                    "",
                ]
            )

        lines.extend(["## 6. 局限性与后续验证 (Limitations & Follow-up)", ""])
        limitations: list[str] = []
        for claim in claim_records:
            limitations.extend(str(item) for item in (claim.get("limitations") or []) if item)
        if not limitations:
            if not has_result_table and not chat_outputs:
                limitations.append("No result table was available; scientific findings cannot yet be assessed.")
            if status != "PASSED":
                limitations.append(
                    f"The current validation status is {status}; unresolved checks must be reviewed before use."
                )
        if inference_level not in {"causal", "causation"}:
            limitations.append("The recorded analysis does not by itself support direct causal claims.")
        for limitation in dict.fromkeys(limitations):
            lines.append(f"- {limitation}")
        lines.append("")

        primer_targets = validation_primers.get("targets", []) if isinstance(validation_primers, dict) else []
        if primer_targets:
            lines.extend(
                [
                    "### 已提供的验证引物",
                    "",
                    "以下内容来自会话中已记录的引物结果；本报告不自动推断其适用性。",
                    "",
                    "| Target | Forward (5'→3') | Reverse (5'→3') | Amplicon | Reference |",
                    "| :--- | :--- | :--- | :---: | :--- |",
                ]
            )
            for target in primer_targets[:8]:
                lines.append(
                    f"| **{_markdown_cell(target.get('gene'))}** "
                    f"| `{_markdown_cell(_as_dict(target.get('forward_primer')).get('sequence'), '')}` "
                    f"| `{_markdown_cell(_as_dict(target.get('reverse_primer')).get('sequence'), '')}` "
                    f"| {_markdown_cell(target.get('amplicon_size'), '')} "
                    f"| `{_markdown_cell(target.get('refseq_accession'), '')}` |"
                )
            lines.append("")

        lines.extend(["## 7. 科学家签署 (Scientist Sign-off)", ""])
        if so_obj:
            lines.extend(
                [
                    "> ### 已记录人工签署",
                    f"> **签署人**: **{so_obj.signer_name}** ({so_obj.signer_role})  ",
                    f"> **决定**: `{so_obj.decision}`  ",
                    f"> **时间**: `{so_obj.signed_at}`  ",
                    f"> **评语**: {so_obj.review_notes or 'No review notes recorded.'}  ",
                    f"> **SHA-256**: `{so_obj.signature_hash}`",
                ]
            )
        else:
            lines.extend(
                [
                    "> ### 未签署",
                    "> 当前没有人工科学复核签名；自动化输出不等同于同行评议或发布批准。",
                ]
            )

        return ScientificReport(
            session_id=session_id,
            title=title,
            abstract=abstract,
            markdown_content="\n".join(lines),
            signoff=so_obj,
        )
