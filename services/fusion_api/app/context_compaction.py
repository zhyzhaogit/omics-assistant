"""Deterministic offline session context compaction into a structured Research Memo."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from services.fusion_api.app.main_models import StoredMessage

if TYPE_CHECKING:
    from services.fusion_api.app.main_models import StoredFile

RESEARCH_MEMO_HEADER = "## 研究上下文备忘（早期对话已压缩）"

_FILENAME_RE = re.compile(
    r"\b[\w./-]+\.(?:csv|tsv|txt|h5ad|loom|fastq|fq|bam|sam|vcf|bed|gtf|gff|xlsx|xls|parquet|rds|rda|json|png|pdf|svg|html|ipynb|py|r)\b",
    re.IGNORECASE,
)

_FINDING_KEYWORD_RE = re.compile(
    r"(?:deseq2|edger|limma|pydeseq2|wilcoxon|t-test|anova|mann-whitney|pca|umap|tsne|gsea|kegg|go\b|"
    r"fdr|padj|p[\s_-]?val|q[\s_-]?val|log2f(?:old)?c(?:hange)?|fc\s*[=<>]|volcano|heatmap|batch|"
    r"upregulated|downregulated|significant|enrichment|cluster|pathway|de_results|"
    r"差异表达|显著|上调|下调|批次|富集|火山图|聚类|回归|检验|校正|阈值|局限|混杂|样本量)",
    re.IGNORECASE,
)

_CJK_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")
_WHITESPACE_RE = re.compile(r"\s+")
_SENTENCE_SPLIT_RE = re.compile(r"(?:\n+|(?<=[。！？.!?])\s+)")


@dataclass(frozen=True, slots=True)
class CompactionResult:
    compacted: bool
    summary: str
    compacted_message_count: int
    remaining_message_count: int
    estimated_tokens_before: int
    estimated_tokens_after: int
    new_messages: list[StoredMessage]


def estimate_text_tokens(text: str) -> int:
    """Estimate token count deterministically with CJK awareness."""
    if not text:
        return 0
    cjk_count = len(_CJK_RE.findall(text))
    non_cjk_count = len(text) - cjk_count
    return cjk_count + math.ceil(non_cjk_count / 4)


def estimate_messages_tokens(messages: list[StoredMessage]) -> int:
    """Estimate total token budget occupied by a session's stored messages."""
    return sum(estimate_text_tokens(msg.content) + 4 for msg in messages)


def _compact_snippet(text: str, *, max_chars: int = 160) -> str:
    cleaned = _WHITESPACE_RE.sub(" ", text).strip()
    cleaned = re.sub(r"^[-*•#\d.\s]+", "", cleaned).strip()
    if len(cleaned) <= max_chars:
        return cleaned
    return f"{cleaned[: max_chars - 1].rstrip()}…"


def _dedupe_append(items: list[str], candidate: str, *, limit: int) -> None:
    if not candidate or len(items) >= limit:
        return
    normalized = candidate.lower()
    if any(existing.lower() == normalized for existing in items):
        return
    items.append(candidate)


def _extract_previous_memo_items(content: str) -> tuple[list[str], list[str]]:
    goals: list[str] = []
    findings: list[str] = []
    section = ""
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if line.startswith("### "):
            section = line
            continue
        if not line.startswith("- "):
            continue
        item = _compact_snippet(line[2:], max_chars=180)
        if "研究目标" in section:
            _dedupe_append(goals, item, limit=6)
        elif "方法与统计" in section:
            _dedupe_append(findings, item, limit=8)
    return goals, findings


def _build_research_memo(
    older_messages: list[StoredMessage],
    *,
    files: list[StoredFile],
    artifacts: list[StoredFile],
) -> str:
    goals: list[str] = []
    findings: list[str] = []
    datasets: list[str] = []

    for stored_file in files:
        label = f"`{stored_file.path}`" if stored_file.path else f"`{stored_file.name}`"
        _dedupe_append(datasets, label, limit=12)

    for msg in older_messages:
        content = msg.content.strip()
        if not content:
            continue
        for match in _FILENAME_RE.findall(content):
            _dedupe_append(datasets, f"`{match}`", limit=12)

        if msg.role == "assistant" and content.startswith(RESEARCH_MEMO_HEADER):
            prev_goals, prev_findings = _extract_previous_memo_items(content)
            for item in prev_goals:
                _dedupe_append(goals, item, limit=6)
            for item in prev_findings:
                _dedupe_append(findings, item, limit=8)
            continue

        if msg.role == "user":
            first_line = next((line.strip() for line in content.splitlines() if line.strip()), content)
            _dedupe_append(goals, _compact_snippet(first_line, max_chars=150), limit=6)
            continue

        matched_for_msg = 0
        fallback_sentence = ""
        for chunk in _SENTENCE_SPLIT_RE.split(content):
            snippet = _compact_snippet(chunk, max_chars=180)
            if len(snippet) < 8:
                continue
            if not fallback_sentence:
                fallback_sentence = snippet
            if _FINDING_KEYWORD_RE.search(snippet):
                _dedupe_append(findings, snippet, limit=8)
                matched_for_msg += 1
                if matched_for_msg >= 2:
                    break
        if matched_for_msg == 0 and fallback_sentence:
            _dedupe_append(findings, fallback_sentence, limit=8)

    artifact_lines: list[str] = []
    for artifact in artifacts[:12]:
        digest_note = f" (SHA-256 `{artifact.sha256[:12]}…`)" if artifact.sha256 else ""
        artifact_lines.append(f"- `{artifact.path}`{digest_note}")
    if len(artifacts) > 12:
        artifact_lines.append(f"- … 以及其余 {len(artifacts) - 12} 个已登记工作区产物")

    sections = [
        RESEARCH_MEMO_HEADER,
        "",
        f"> 已将早期 {len(older_messages)} 条历史消息压缩为结构化研究备忘；"
        "工作区物理文件、已上传输入数据、运行记录及 SHA-256 产物账本均保持 100% 完整未变。",
    ]

    sections.append("")
    sections.append("### 研究目标与用户指令")
    if goals:
        sections.extend(f"- {item}" for item in goals)
    else:
        sections.append("- （早期对话中未提取到独立用户目标）")

    sections.append("")
    sections.append("### 数据集与输入文件")
    if datasets:
        sections.extend(f"- {item}" for item in datasets)
    else:
        sections.append("- （暂无已登记或提及的数据集文件）")

    sections.append("")
    sections.append("### 关键方法与统计发现")
    if findings:
        sections.extend(f"- {item}" for item in findings)
    else:
        sections.append("- （早期对话中未记录具体统计结果，详见近期消息或工作区产物）")

    sections.append("")
    sections.append("### 工作区产物（SHA-256 账本完整保留）")
    if artifact_lines:
        sections.extend(artifact_lines)
    else:
        sections.append("- （当前暂无已登记产物）")

    return "\n".join(sections)


def compact_session_messages(
    messages: list[StoredMessage],
    *,
    keep_recent_messages: int = 4,
    files: list[StoredFile] | None = None,
    artifacts: list[StoredFile] | None = None,
) -> CompactionResult:
    """Compact older session messages into a single structured Research Memo message."""
    tokens_before = estimate_messages_tokens(messages)
    keep = max(0, keep_recent_messages)

    if not messages or len(messages) <= keep:
        return CompactionResult(
            compacted=False,
            summary="",
            compacted_message_count=0,
            remaining_message_count=len(messages),
            estimated_tokens_before=tokens_before,
            estimated_tokens_after=tokens_before,
            new_messages=list(messages),
        )

    split_index = len(messages) - keep
    older = messages[:split_index]
    recent = messages[split_index:]

    # Idempotent guard: do not re-wrap a session whose only older message is already a compacted memo.
    if len(older) == 1 and older[0].role == "assistant" and older[0].content.startswith(RESEARCH_MEMO_HEADER):
        return CompactionResult(
            compacted=False,
            summary="",
            compacted_message_count=0,
            remaining_message_count=len(messages),
            estimated_tokens_before=tokens_before,
            estimated_tokens_after=tokens_before,
            new_messages=list(messages),
        )

    summary = _build_research_memo(older, files=files or [], artifacts=artifacts or [])
    memo_message = StoredMessage(role="assistant", content=summary)
    new_messages = [memo_message, *recent]
    tokens_after = estimate_messages_tokens(new_messages)

    return CompactionResult(
        compacted=True,
        summary=summary,
        compacted_message_count=len(older),
        remaining_message_count=len(new_messages),
        estimated_tokens_before=tokens_before,
        estimated_tokens_after=tokens_after,
        new_messages=new_messages,
    )
