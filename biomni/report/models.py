"""Data models for Scientific Report Generation and Scientist Sign-off."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any


@dataclass(slots=True)
class ScientistSignoff:
    """Cryptographic peer-review sign-off by a qualified human scientist."""

    signoff_id: str = field(default_factory=lambda: f"sign-{uuid.uuid4().hex[:8]}")
    session_id: str = ""
    signer_name: str = ""
    signer_role: str = (
        "Principal Investigator"  # e.g. "Principal Investigator", "Senior Bioinformatician", "Domain Specialist"
    )
    decision: str = (
        "APPROVED_FOR_PUBLICATION"  # "APPROVED_FOR_PUBLICATION", "QUALIFIED_WITH_CAVEATS", "REVISE_REQUIRED"
    )
    review_notes: str = ""
    signature_hash: str = ""
    signed_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    def compute_signature_hash(self, content: str) -> str:
        """Compute cryptographic SHA-256 hash over report content and signer metadata."""
        payload = f"{self.session_id}:{self.signer_name}:{self.decision}:{self.signed_at}:{content}"
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        return {
            "signoff_id": self.signoff_id,
            "session_id": self.session_id,
            "signer_name": self.signer_name,
            "signer_role": self.signer_role,
            "decision": self.decision,
            "review_notes": self.review_notes,
            "signature_hash": self.signature_hash,
            "signed_at": self.signed_at,
        }


@dataclass(slots=True)
class ScientificReport:
    """Comprehensive academic research report synthesizing pipeline artifacts and sign-off."""

    report_id: str = field(default_factory=lambda: f"rep-{uuid.uuid4().hex[:8]}")
    session_id: str = ""
    title: str = ""
    abstract: str = ""
    markdown_content: str = ""
    signoff: ScientistSignoff | None = None
    generated_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "report_id": self.report_id,
            "session_id": self.session_id,
            "title": self.title,
            "abstract": self.abstract,
            "markdown_content": self.markdown_content,
            "signoff": self.signoff.to_dict() if self.signoff else None,
            "generated_at": self.generated_at,
        }
