"""Offline contract tests for plan approval classification and PlanApprovalGate."""

from __future__ import annotations

from omics_assistant.agent.plan_approval import PlanApprovalGate, is_readonly_inspection_code


def test_readonly_inspection_code_classifier_allows_inspection_and_gates_heavy_work():
    assert is_readonly_inspection_code(
        "import pandas as pd\ndf = pd.read_csv('counts.csv')\nprint(df.shape, df.isna().sum())"
    )
    assert is_readonly_inspection_code("pd.crosstab(meta['group'], meta['batch'])")
    assert is_readonly_inspection_code("ls -la uploads && head -n 5 uploads/counts.csv")
    assert not is_readonly_inspection_code(
        "from pydeseq2.dds import DeseqDataSet\ndds = DeseqDataSet(counts=df, metadata=meta)"
    )
    assert not is_readonly_inspection_code("library(DESeq2)\ndds <- DESeqDataSetFromMatrix(counts, meta, ~ condition)")
    assert not is_readonly_inspection_code("import matplotlib.pyplot as plt\nplt.savefig('volcano.png')")
    assert not is_readonly_inspection_code("df.to_csv('results/deg.csv')")


def test_plan_approval_gate_supports_pre_wait_resolution_and_cancel():
    gate = PlanApprovalGate()
    gate.open("apr-1")
    assert gate.resolve("apr-1", "edit_and_resume", feedback="Use Control as reference") is True
    assert gate.resolve("apr-1", "approve") is False  # already decided
    decision = gate.wait("apr-1", timeout_seconds=1.0)
    assert decision.action == "edit_and_resume"
    assert decision.feedback == "Use Control as reference"

    gate2 = PlanApprovalGate()
    gate2.open("apr-2")
    gate2.cancel()
    cancelled = gate2.wait("apr-2", timeout_seconds=1.0)
    assert cancelled.action == "cancel"
