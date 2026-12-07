"""Checkpoint gate and read-only inspection heuristics for A1 HITL plan approval."""

from __future__ import annotations

import os
import re
import threading
import time
from dataclasses import dataclass
from typing import Literal

ApprovalAction = Literal["approve", "edit_and_resume", "reject", "cancel", "timeout"]

DEFAULT_PLAN_APPROVAL_TIMEOUT_SECONDS = 540.0

_HEAVY_OR_WRITE_PATTERNS: tuple[re.Pattern[str], ...] = (
    # File writes & figure exports (Python / R / Bash)
    re.compile(r"\.\s*to_(?:csv|excel|parquet|pickle|json|html|feather|hdf|h5ad)\s*\("),
    re.compile(r"\.\s*(?:savefig|write_html|write_image|write_text|write_bytes)\s*\("),
    re.compile(r"\b(?:write\.csv|write\.csv2|write\.table|write_tsv|write_csv|writeLines|saveRDS|ggsave)\s*\("),
    re.compile(r"\b(?:pdf|png|svg|jpeg|tiff)\s*\(\s*['\"]"),
    re.compile(r"\bopen\s*\([^)]*,\s*['\"][wax+]"),
    re.compile(r"\bshutil\.(?:copy|move|rmtree)\b"),
    re.compile(r"\bos\.(?:remove|unlink|rmdir)\b"),
    re.compile(r"(?:^|\s)>>?\s*\S"),
    # Statistical modeling, differential expression, single-cell, enrichment, plotting
    re.compile(
        r"\b(?:DeseqDataSet|DeseqStats|DESeqDataSet|DESeq2|DESeq|edgeR|limma|Seurat|scanpy|"
        r"gseapy|clusterProfiler|enrichGO|enrichKEGG|EnhancedVolcano|ComplexHeatmap|pheatmap|"
        r"CoxPHFitter|KaplanMeierFitter)\b"
    ),
    re.compile(r"\b(?:sc\.pp|sc\.tl|sc\.pl|sns\.|plt\.|ggplot|plotly|statsmodels|scipy\.stats|sklearn)\b"),
    re.compile(r"\b(?:subprocess\.|Rscript\b)"),
)


@dataclass(frozen=True, slots=True)
class PlanApprovalDecision:
    """Resolved human or lifecycle outcome for a suspended plan approval checkpoint."""

    approval_id: str
    action: ApprovalAction
    feedback: str | None = None


def resolve_plan_approval_timeout_seconds(default: float = DEFAULT_PLAN_APPROVAL_TIMEOUT_SECONDS) -> float:
    """Read BIOMNI_PLAN_APPROVAL_TIMEOUT_SECONDS with a positive float fallback."""
    raw = os.getenv("BIOMNI_PLAN_APPROVAL_TIMEOUT_SECONDS", "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def is_readonly_inspection_code(code: str) -> bool:
    """Return True when code looks like lightweight read-only data inspection.

    Read-only inspection (reading headers, shapes, missing values, group counts,
    crosstabs, directory listings) runs automatically even in ``plan`` mode.
    Heavy modeling, plotting, or writing deliverables returns False so ``plan``
    mode pauses for human confirmation before running it.
    """
    if not code or not code.strip():
        return True
    non_empty_lines = [line for line in code.splitlines() if line.strip() and not line.strip().startswith("#")]
    if len(non_empty_lines) > 60:
        return False
    return not any(pattern.search(code) for pattern in _HEAVY_OR_WRITE_PATTERNS)


def format_plan_mode_instruction() -> str:
    """Return prompt guidance injected when the user selects ``execution_mode='plan'``."""
    return (
        "[Plan Mode — Data Inspection First, Then Human Approval]\n"
        "- The user enabled Plan mode (`execution_mode='plan'`).\n"
        "- Step 1 (Automatic Read-Only Inspection): If workspace or attached data files exist and have not "
        "been inspected yet, run lightweight read-only inspection via `<execute>` to check file headers, "
        "dimensions, missing values, sample ID alignment, and group/condition crosstabs. Read-only inspection "
        "runs automatically without interrupting the user.\n"
        "- Step 2 (Propose Plan & Pause): After inspection (before running statistical models, differential "
        "expression, plotting, or writing output deliverables), emit a structured plan approval request:\n"
        '  <tool_call>{"name":"EnterPlanMode","arguments":{"approval_id":"plan-check-1",'
        '"summary":"Concise summary of inspected data facts and proposed analysis plan",'
        '"steps":[{"title":"Step description","status":"pending"}],'
        '"inspected_context":{"files":[],"notes":"key findings"}}}</tool_call>\n'
        "  Do NOT run heavy computation or emit `<solution>` in that turn; execution will pause cleanly for "
        "the user to approve, request modifications (`edit_and_resume`), or reject.\n"
        "- Step 3 (Resume In-Place): Once approved or modified by the user, execute the approved analysis in "
        "full and deliver verified results.\n"
    )


class PlanApprovalGate:
    """Thread-safe per-run checkpoint gate for genuine HITL suspension and in-place resume."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._events: dict[str, threading.Event] = {}
        self._decisions: dict[str, PlanApprovalDecision] = {}
        self._pending_id: str | None = None
        self._cancelled = False

    def open(self, approval_id: str) -> None:
        """Register an approval checkpoint before yielding the pending event to the stream."""
        if not approval_id:
            raise ValueError("approval_id is required")
        with self._lock:
            self._pending_id = approval_id
            event = self._events.get(approval_id)
            if event is None:
                event = threading.Event()
                self._events[approval_id] = event
            if self._cancelled:
                event.set()

    def pending_approval_id(self) -> str | None:
        with self._lock:
            return self._pending_id

    def resolve(
        self,
        approval_id: str,
        action: Literal["approve", "edit_and_resume", "reject"],
        *,
        feedback: str | None = None,
    ) -> bool:
        """Deliver a human decision and wake the suspended checkpoint immediately."""
        if not approval_id or action not in {"approve", "edit_and_resume", "reject"}:
            return False
        with self._lock:
            if self._cancelled:
                return False
            if approval_id in self._decisions:
                return False
            if approval_id not in self._events and self._pending_id != approval_id:
                return False
            self._decisions[approval_id] = PlanApprovalDecision(
                approval_id=approval_id,
                action=action,
                feedback=feedback.strip() if isinstance(feedback, str) and feedback.strip() else None,
            )
            event = self._events.setdefault(approval_id, threading.Event())
            event.set()
            return True

    def cancel(self) -> None:
        """Wake any suspended checkpoint immediately due to explicit run cancellation."""
        with self._lock:
            self._cancelled = True
            for event in self._events.values():
                event.set()

    def wait(
        self,
        approval_id: str,
        *,
        timeout_seconds: float,
        cancel_event: threading.Event | None = None,
    ) -> PlanApprovalDecision:
        """Block the worker thread cleanly until resolved, cancelled, or timed out."""
        with self._lock:
            event = self._events.setdefault(approval_id, threading.Event())
            if self._cancelled:
                event.set()

        deadline = time.monotonic() + max(0.01, timeout_seconds)
        try:
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    return PlanApprovalDecision(approval_id=approval_id, action="cancel")
                with self._lock:
                    if approval_id in self._decisions:
                        return self._decisions[approval_id]
                    if self._cancelled:
                        return PlanApprovalDecision(approval_id=approval_id, action="cancel")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    with self._lock:
                        if approval_id in self._decisions:
                            return self._decisions[approval_id]
                        if self._cancelled:
                            return PlanApprovalDecision(approval_id=approval_id, action="cancel")
                        decision = PlanApprovalDecision(approval_id=approval_id, action="timeout")
                        self._decisions[approval_id] = decision
                        return decision
                wait_slice = min(remaining, 0.1) if cancel_event is not None else remaining
                event.wait(timeout=wait_slice)
        finally:
            with self._lock:
                if self._pending_id == approval_id:
                    self._pending_id = None
