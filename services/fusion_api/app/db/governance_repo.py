from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import AbstractContextManager, nullcontext
from copy import deepcopy
from pathlib import Path
from typing import Any
from uuid import uuid4

from services.fusion_api.app.main_models import (
    DEFAULT_DISABLED_USER_ID,
    DEFAULT_PROJECT_DESCRIPTION,
    DEFAULT_PROJECT_ID,
    DEFAULT_PROJECT_TITLE,
    AuthenticatedUser,
    ChatSession,
    EventRecord,
    PlanApprovalRecord,
    ProjectRecord,
    RunRecord,
    StoredFile,
    StoredMessage,
    StoredPlanStep,
    StoredReplay,
    StoredTrace,
    UserScope,
    UserSessionRecord,
    _now,
    default_project_id_for_user,
)


class GovernanceRepoMixin:
    def save_research_contract(self, session_id: str, contract: dict[str, Any]) -> None:
        now = _now()
        with self._connection_context() as conn:
            project_id = contract.get("project_id", DEFAULT_PROJECT_ID)
            conn.execute(
                """
                INSERT INTO research_contracts (session_id, project_id, contract_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    contract_json = excluded.contract_json,
                    updated_at = excluded.updated_at
                """,
                (session_id, project_id, json.dumps(contract, ensure_ascii=False), now, now),
            )
            self._touch(conn, session_id)

    def get_research_contract(self, session_id: str) -> dict[str, Any] | None:
        with self._connection_context() as conn:
            row = conn.execute(
                "SELECT contract_json FROM research_contracts WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if row is None:
                return None
            return json.loads(row["contract_json"])

    def save_dataset_manifest(self, session_id: str, manifest: dict[str, Any]) -> None:
        now = _now()
        dataset_id = manifest.get("dataset_id", f"dataset-{session_id}")
        with self._connection_context() as conn:
            conn.execute(
                """
                INSERT INTO dataset_manifests (session_id, dataset_id, manifest_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    dataset_id = excluded.dataset_id,
                    manifest_json = excluded.manifest_json,
                    updated_at = excluded.updated_at
                """,
                (session_id, dataset_id, json.dumps(manifest, ensure_ascii=False), now, now),
            )
            self._touch(conn, session_id)

    def get_dataset_manifest(self, session_id: str) -> dict[str, Any] | None:
        with self._connection_context() as conn:
            row = conn.execute(
                "SELECT manifest_json FROM dataset_manifests WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if row is None:
                return None
            return json.loads(row["manifest_json"])

    def save_validation_results(self, session_id: str, results: list[dict[str, Any]]) -> None:
        now = _now()
        with self._connection_context() as conn:
            conn.execute("DELETE FROM validation_results WHERE session_id = ?", (session_id,))
            for r in results:
                conn.execute(
                    """
                    INSERT INTO validation_results (session_id, gate_type, check_name, passed, severity, message, details_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        session_id,
                        r.get("gate_type", "computational"),
                        r.get("check_name", "unnamed"),
                        1 if r.get("passed", False) else 0,
                        r.get("severity", "INFO"),
                        r.get("message", ""),
                        json.dumps(r.get("details", {}), ensure_ascii=False),
                        now,
                    ),
                )
            self._touch(conn, session_id)

    def get_validation_results(self, session_id: str) -> list[dict[str, Any]]:
        with self._connection_context() as conn:
            rows = conn.execute(
                "SELECT gate_type, check_name, passed, severity, message, details_json, created_at FROM validation_results WHERE session_id = ? ORDER BY id ASC",
                (session_id,),
            ).fetchall()
            return [
                {
                    "gate_type": row["gate_type"],
                    "check_name": row["check_name"],
                    "passed": bool(row["passed"]),
                    "severity": row["severity"],
                    "message": row["message"],
                    "details": json.loads(row["details_json"]) if row["details_json"] else {},
                    "created_at": row["created_at"],
                }
                for row in rows
            ]

    def save_claim(self, session_id: str, claim: dict[str, Any]) -> None:
        now = _now()
        claim_id = claim.get("claim_id", f"claim-{uuid4().hex[:8]}")
        with self._connection_context() as conn:
            cols = {row["name"] for row in conn.execute("PRAGMA table_info(claims)").fetchall()}
            if "statement" in cols:
                conn.execute(
                    """
                    INSERT INTO claims (claim_id, session_id, statement, claim_type, supporting_artifacts, effect_summary, confidence, created_at, claim_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(claim_id) DO UPDATE SET
                        session_id = excluded.session_id,
                        statement = excluded.statement,
                        claim_type = excluded.claim_type,
                        supporting_artifacts = excluded.supporting_artifacts,
                        effect_summary = excluded.effect_summary,
                        confidence = excluded.confidence,
                        claim_json = excluded.claim_json
                    """,
                    (
                        claim_id,
                        session_id,
                        claim.get("statement", ""),
                        claim.get("claim_type", "association"),
                        json.dumps(claim.get("supporting_artifacts", []), ensure_ascii=False),
                        json.dumps(claim.get("effect_summary", {}), ensure_ascii=False),
                        claim.get("confidence", "high"),
                        now,
                        json.dumps(claim, ensure_ascii=False),
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO claims (claim_id, session_id, claim_json, created_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(claim_id) DO UPDATE SET
                        session_id = excluded.session_id,
                        claim_json = excluded.claim_json
                    """,
                    (
                        claim_id,
                        session_id,
                        json.dumps(claim, ensure_ascii=False),
                        now,
                    ),
                )
            self._touch(conn, session_id)

    def get_claims(self, session_id: str) -> list[dict[str, Any]]:
        with self._connection_context() as conn:
            rows = conn.execute(
                "SELECT claim_json FROM claims WHERE session_id = ?",
                (session_id,),
            ).fetchall()
            return [json.loads(row["claim_json"]) for row in rows if row["claim_json"]]

    def save_evidences(self, session_id: str, evidences: list[dict[str, Any]]) -> None:
        now = _now()
        with self._connection_context() as conn:
            conn.execute("DELETE FROM evidences WHERE session_id = ?", (session_id,))
            for ev in evidences:
                ev_id = ev.get("evidence_id", f"ev-{uuid4().hex[:8]}")
                conn.execute(
                    """
                    INSERT INTO evidences (evidence_id, session_id, evidence_json, created_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(evidence_id) DO UPDATE SET
                        evidence_json = excluded.evidence_json
                    """,
                    (ev_id, session_id, json.dumps(ev, ensure_ascii=False), now),
                )
            self._touch(conn, session_id)

    def get_evidences(self, session_id: str) -> list[dict[str, Any]]:
        with self._connection_context() as conn:
            rows = conn.execute(
                "SELECT evidence_json FROM evidences WHERE session_id = ?",
                (session_id,),
            ).fetchall()
            return [json.loads(row["evidence_json"]) for row in rows if row["evidence_json"]]

    def save_research_brief(self, session_id: str, brief: dict[str, Any]) -> None:
        now = _now()
        brief_id = brief.get("brief_id", f"brief-{uuid4().hex[:8]}")
        with self._connection_context() as conn:
            conn.execute(
                """
                INSERT INTO research_briefs (session_id, brief_id, brief_json, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    brief_id = excluded.brief_id,
                    brief_json = excluded.brief_json,
                    created_at = excluded.created_at
                """,
                (session_id, brief_id, json.dumps(brief, ensure_ascii=False), now),
            )
            self._touch(conn, session_id)

    def get_research_brief(self, session_id: str) -> dict[str, Any] | None:
        with self._connection_context() as conn:
            row = conn.execute(
                "SELECT brief_json FROM research_briefs WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if row is None:
                return None
            return json.loads(row["brief_json"])

    def save_critic_review(self, session_id: str, review: dict[str, Any]) -> None:
        now = _now()
        review_id = review.get("review_id", f"rev-{uuid4().hex[:8]}")
        with self._connection_context() as conn:
            conn.execute(
                """
                INSERT INTO critic_reviews (session_id, review_id, review_json, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    review_id = excluded.review_id,
                    review_json = excluded.review_json,
                    created_at = excluded.created_at
                """,
                (session_id, review_id, json.dumps(review, ensure_ascii=False), now),
            )
            self._touch(conn, session_id)

    def get_critic_review(self, session_id: str) -> dict[str, Any] | None:
        with self._connection_context() as conn:
            row = conn.execute(
                "SELECT review_json FROM critic_reviews WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if row is None:
                return None
            return json.loads(row["review_json"])

    def save_signoff(self, session_id: str, signoff: dict[str, Any]) -> None:
        now = _now()
        signoff_id = signoff.get("signoff_id", f"sign-{uuid4().hex[:8]}")
        signer_name = signoff.get("signer_name", "")
        decision = signoff.get("decision", "APPROVED_FOR_PUBLICATION")
        with self._connection_context() as conn:
            conn.execute(
                """
                INSERT INTO scientist_signoffs (session_id, signoff_id, signer_name, decision, signoff_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    signoff_id = excluded.signoff_id,
                    signer_name = excluded.signer_name,
                    decision = excluded.decision,
                    signoff_json = excluded.signoff_json,
                    created_at = excluded.created_at
                """,
                (session_id, signoff_id, signer_name, decision, json.dumps(signoff, ensure_ascii=False), now),
            )
            self._touch(conn, session_id)

    def get_signoff(self, session_id: str) -> dict[str, Any] | None:
        with self._connection_context() as conn:
            row = conn.execute(
                "SELECT signoff_json FROM scientist_signoffs WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if row is None:
                return None
            return json.loads(row["signoff_json"])

    def save_scientific_memory(self, memory: dict[str, Any]) -> None:
        now = _now()
        mem_id = memory.get("memory_id")
        proj_id = memory.get("project_id")
        sess_id = memory.get("session_id")
        m_type = memory.get("memory_type", "semantic")
        scope = memory.get("scope", "project")
        organism = memory.get("organism")
        assay = memory.get("assay")
        condition = memory.get("condition")
        gen = 1 if memory.get("generalizable") else 0
        conf = memory.get("confidence", "medium")
        approved_by = memory.get("approved_by")
        stmt = memory.get("statement", "")
        with self._connection_context() as conn:
            conn.execute(
                """
                INSERT INTO scientific_memories (
                    memory_id, project_id, session_id, memory_type, scope,
                    organism, assay, condition, generalizable, confidence,
                    approved_by, statement, memory_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(memory_id) DO UPDATE SET
                    project_id = excluded.project_id,
                    session_id = excluded.session_id,
                    memory_type = excluded.memory_type,
                    scope = excluded.scope,
                    organism = excluded.organism,
                    assay = excluded.assay,
                    condition = excluded.condition,
                    generalizable = excluded.generalizable,
                    confidence = excluded.confidence,
                    approved_by = excluded.approved_by,
                    statement = excluded.statement,
                    memory_json = excluded.memory_json,
                    created_at = excluded.created_at
                """,
                (
                    mem_id, proj_id, sess_id, m_type, scope,
                    organism, assay, condition, gen, conf,
                    approved_by, stmt, json.dumps(memory, ensure_ascii=False), now,
                ),
            )
            if sess_id:
                self._touch(conn, sess_id)

    def get_scientific_memory(self, memory_id: str) -> dict[str, Any] | None:
        with self._connection_context() as conn:
            row = conn.execute(
                "SELECT memory_json FROM scientific_memories WHERE memory_id = ?",
                (memory_id,),
            ).fetchone()
            if row is None:
                return None
            return json.loads(row["memory_json"])

    def list_scientific_memories(
        self,
        project_id: str | None = None,
        include_global: bool = True,
    ) -> list[dict[str, Any]]:
        with self._connection_context() as conn:
            if project_id and include_global:
                rows = conn.execute(
                    "SELECT memory_json FROM scientific_memories WHERE project_id = ? OR scope = 'global' ORDER BY created_at DESC",
                    (project_id,),
                ).fetchall()
            elif project_id:
                rows = conn.execute(
                    "SELECT memory_json FROM scientific_memories WHERE project_id = ? ORDER BY created_at DESC",
                    (project_id,),
                ).fetchall()
            elif include_global:
                rows = conn.execute(
                    "SELECT memory_json FROM scientific_memories WHERE scope = 'global' ORDER BY created_at DESC"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT memory_json FROM scientific_memories ORDER BY created_at DESC"
                ).fetchall()
            return [json.loads(row["memory_json"]) for row in rows if row["memory_json"]]

