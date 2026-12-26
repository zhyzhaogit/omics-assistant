"""Data models for Scientific Report Generation and Scientist Sign-off."""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any


@dataclass(slots=True)
class ScientistSignoff:
    """Human review record with a digest of the frozen report and review fields."""

    signoff_id: str = field(default_factory=lambda: f"sign-{uuid.uuid4().hex[:8]}")
    session_id: str = ""
    run_id: str = ""
    signer_name: str = ""
    signer_role: str = "未记录"
    decision: str = "未记录"
    review_notes: str = ""
    signature_hash: str = ""
    signed_at: str = "未记录"

    def compute_signature_hash(self, content: str) -> str:
        """Bind the review to the original Markdown, before display-only additions."""
        if not self.run_id or not self.session_id:
            raise ValueError("Review digest requires a session and run")
        payload = json.dumps(
            {
                "session_id": self.session_id,
                "run_id": self.run_id,
                "signer_name": self.signer_name,
                "signer_role": self.signer_role,
                "decision": self.decision,
                "review_notes": self.review_notes,
                "signed_at": self.signed_at,
                "markdown_content": content,
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        return {
            "signoff_id": self.signoff_id,
            "run_id": self.run_id,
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
