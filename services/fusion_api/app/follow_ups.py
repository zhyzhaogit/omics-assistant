"""Deterministic, session-grounded post-turn follow-up suggestions."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from services.fusion_api.app.main_models import ChatSession
    from services.fusion_api.app.storage import FusionStorage


def build_follow_up_suggestions(
    storage: FusionStorage,
    session: ChatSession,
    *,
    lang: str = "zh",
    max_items: int = 3,
) -> list[dict[str, str]]:
    """Derive concrete follow-up actions strictly from real session state (zero static filler)."""
    is_zh = lang.lower().startswith("zh")
    has_assistant = any(msg.role == "assistant" and msg.content.strip() for msg in session.messages)
    if not has_assistant:
        return []

    runs = storage.list_runs(session.id)
    if any(run.status in {"queued", "running", "awaiting_approval"} for run in runs):
        return []

    artifact_names = [item.name.lower() for item in session.artifacts]
    file_names = [item.name.lower() for item in session.files]
    joined_artifacts = " ".join(artifact_names)
    joined_files = " ".join(file_names)
    last_reply = next((m.content for m in reversed(session.messages) if m.role == "assistant"), "").lower()

    validations = storage.get_validation_results(session.id)
    failed_checks = [
        str(v.get("check_name") or "").strip()
        for v in validations
        if isinstance(v, dict)
        and not v.get("passed", True)
        and str(v.get("severity") or "").upper() in {"ERROR", "WARN", "WARNING", "CRITICAL"}
    ]
    failed_checks = [name for name in failed_checks if name]

    suggestions: list[dict[str, str]] = []

    if failed_checks:
        check_label = failed_checks[0].replace("_", " ")
        suggestions.append(
            {
                "id": "resolve-validation",
                "kind": "governance",
                "label": f"排查未通过校验：{check_label}" if is_zh else f"Inspect check: {check_label}",
                "prompt": (
                    f"请解释校验项 {failed_checks[0]} 未通过的原因，并给出修正方案与重新验证脚本。"
                    if is_zh
                    else f"Explain why validation check {failed_checks[0]} failed, propose a fix, and re-verify it."
                ),
            }
        )

    has_de = any(
        token in joined_artifacts
        for token in ("deseq", "deg", "de_results", "diff_expr", "differential", "edger", "limma")
    )
    has_enrichment = any(
        token in joined_artifacts for token in ("enrich", "go_", "kegg", "gsea", "pathway", "reactome")
    )
    has_plot = any(name.endswith((".png", ".pdf", ".svg")) for name in artifact_names)
    has_counts = any(token in joined_files for token in ("count", "matrix", "expr", "tpm", "fpkm"))

    if has_de and not has_enrichment:
        suggestions.append(
            {
                "id": "pathway-enrichment",
                "kind": "analysis",
                "label": "继续做 GO/KEGG 通路富集" if is_zh else "Run GO/KEGG enrichment",
                "prompt": (
                    "基于当前已生成的差异表达结果表，按显著上下调基因分别执行 GO/KEGG 通路富集分析并输出汇总表和气泡图。"
                    if is_zh
                    else "Using the generated differential expression table, run GO/KEGG pathway enrichment separately for up- and down-regulated genes and save a summary table and dot plot."
                ),
            }
        )
    elif has_counts and not has_de and not has_plot:
        suggestions.append(
            {
                "id": "differential-analysis",
                "kind": "analysis",
                "label": "执行差异表达分析" if is_zh else "Run differential expression",
                "prompt": (
                    "先核对已上传表达矩阵与样本元数据分组列，向我确认实验设计与对比方向后，再执行差异表达分析。"
                    if is_zh
                    else "Inspect the uploaded expression matrix and metadata group columns, confirm the study design and contrast direction with me, then run differential expression."
                ),
            }
        )

    if has_de and not any(token in joined_artifacts for token in ("volcano", "heatmap", "pca")):
        suggestions.append(
            {
                "id": "publication-plots",
                "kind": "visualization",
                "label": "补充火山图与热图" if is_zh else "Generate volcano plot & heatmap",
                "prompt": (
                    "基于现有差异表达结果绘制出版级火山图和 Top 差异基因热图，并保存可复现绘图脚本。"
                    if is_zh
                    else "Generate a publication-quality volcano plot and top-DEG heatmap from the existing results and save a reproducible plotting script."
                ),
            }
        )

    if has_de or "qpcr" in last_reply or "primer" in last_reply or "显著" in last_reply:
        if any(token in joined_artifacts for token in ("deg", "deseq", "de_results", "diff_expr")):
            suggestions.append(
                {
                    "id": "validation-primers",
                    "kind": "validation",
                    "label": "列出 Top 基因并设计验证引物" if is_zh else "Design qPCR validation primers",
                    "prompt": (
                        "从差异表达结果中筛选最显著且生物学意义明确的 3-5 个候选基因，整理其统计指标并建议 qPCR 验证方案。"
                        if is_zh
                        else "Select the top 3-5 statistically significant candidate genes from the DE results, summarize their metrics, and propose a qPCR validation plan."
                    ),
                }
            )

    if session.artifacts and not storage.get_signoff(session.id):
        suggestions.append(
            {
                "id": "reproducibility-check",
                "kind": "reproducibility",
                "label": "核查结果文件与复现脚本" if is_zh else "Verify artifacts & repro script",
                "prompt": (
                    "请逐一核对本次生成的关键结果文件与可复现脚本，总结输入参数、环境依赖及核心局限性。"
                    if is_zh
                    else "Review the generated result files and reproducible script, summarizing input parameters, dependencies, and key caveats."
                ),
            }
        )

    return suggestions[:max_items]
