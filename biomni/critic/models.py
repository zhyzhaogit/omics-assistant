"""Data models for Scientific Critic Agent adversarial review."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class CriticVerdict(str, Enum):
    """Overall review verdict issued by Critic Agent."""

    APPROVED = "APPROVED"
    APPROVED_WITH_WARNINGS = "APPROVED_WITH_WARNINGS"
    REVISE_REQUIRED = "REVISE_REQUIRED"
    MANDATORY_HUMAN_CHECKPOINT = "MANDATORY_HUMAN_CHECKPOINT"


@dataclass(slots=True)
class CriticFinding:
    """Individual adversarial challenge or critique identified during review."""

    finding_id: str = field(default_factory=lambda: f"crit-{uuid.uuid4().hex[:8]}")
    severity: str = "MODERATE"  # "CRITICAL", "HIGH", "MODERATE", "LOW", "INFO"
    category: str = "GENERAL"  # "CAUSAL_OVERCLAIM", "ENGINE_DISCORDANCE", "UNDERPOWERED_DESIGN", "BORDERLINE_CALL", "TECHNICAL_CONFOUND"
    target_gene_or_claim: str = ""
    description: str = ""
    recommendation: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "finding_id": self.finding_id,
            "severity": self.severity,
            "category": self.category,
            "target_gene_or_claim": self.target_gene_or_claim,
            "description": self.description,
            "recommendation": self.recommendation,
        }


@dataclass(slots=True)
class CriticReview:
    """Comprehensive adversarial review produced by Scientific Critic Agent."""

    review_id: str = field(default_factory=lambda: f"rev-{uuid.uuid4().hex[:8]}")
    session_id: str = ""
    verdict: CriticVerdict = CriticVerdict.APPROVED
    summary: str = ""
    findings: list[CriticFinding] = field(default_factory=list)
    risk_score: float = 0.0  # 0.0 (safe) to 1.0 (unacceptable risk)
    reviewed_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "review_id": self.review_id,
            "session_id": self.session_id,
            "verdict": self.verdict.value if isinstance(self.verdict, CriticVerdict) else str(self.verdict),
            "summary": self.summary,
            "findings": [f.to_dict() for f in self.findings],
            "risk_score": round(self.risk_score, 2),
            "reviewed_at": self.reviewed_at,
        }
