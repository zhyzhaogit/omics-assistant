"""Scientific Critic Agent for adversarial methodology, multi-omics results, and memory concordance review."""

from __future__ import annotations

import math
import re
from typing import Any

import pandas as pd

from omics_assistant.critic.models import CriticFinding, CriticReview, CriticVerdict

_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "from",
        "that",
        "this",
        "into",
        "across",
        "between",
        "among",
        "after",
        "before",
        "under",
        "over",
        "mean",
        "median",
        "log2fc",
        "logfc",
        "padj",
        "pval",
        "pvalue",
        "fdr",
        "gene",
        "genes",
        "protein",
        "proteins",
        "metabolite",
        "metabolites",
        "feature",
        "features",
        "pathway",
        "pathways",
        "treatment",
        "treated",
        "control",
        "controls",
        "response",
        "significant",
        "significantly",
        "strongly",
        "caused",
        "causes",
        "associated",
        "association",
        "upregulated",
        "upregulation",
        "downregulated",
        "downregulation",
        "increased",
        "decreased",
        "elevated",
        "suppressed",
        "induced",
        "repressed",
        "cohort",
        "sample",
        "samples",
        "group",
        "groups",
        "hazard",
        "ratio",
        "survival",
        "clinical",
        "human",
        "mouse",
        "cell",
        "cells",
        "tissue",
        "airway",
        "smooth",
        "muscle",
        "analysis",
        "results",
        "study",
        "model",
    }
)

_SYMBOL_TOKEN_RE = re.compile(r"\b([A-Za-z][A-Za-z0-9_-]{2,28})\b")

_UP_TERMS = (
    "upregulat",
    "induc",
    "elevat",
    "increas",
    "activat",
    "enrich",
    "higher expression",
    "high risk",
    "poor prognosis",
    "上调",
    "升高",
    "激活",
    "富集",
    "高表达",
    "不良预后",
)
_DOWN_TERMS = (
    "downregulat",
    "suppress",
    "decreas",
    "repress",
    "deplet",
    "reduc",
    "lower expression",
    "protective",
    "favorable prognosis",
    "下调",
    "降低",
    "抑制",
    "耗竭",
    "低表达",
    "保护性",
)

_CONFOUNDER_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("donor/subject pairing", ("donor", "paired subject", "patient pairing", "供体", "配对个体")),
    ("batch effect", ("batch", "run_batch", "plate effect", "批次效应", "实验批次")),
    ("sex covariate", ("sex", "gender", "性别混杂")),
    ("age covariate", ("age", "年龄混杂")),
)


def _extract_candidate_symbols(text: str) -> dict[str, str]:
    """Return mapping of lowercase token -> canonical display symbol for candidate bio identifiers."""
    found: dict[str, str] = {}
    for match in _SYMBOL_TOKEN_RE.finditer(text):
        raw = match.group(1)
        lower = raw.lower()
        if lower in _STOPWORDS:
            continue
        # Prioritize tokens containing digits, uppercase characters, hyphens, or underscores (gene/protein/pathway IDs)
        has_bio_shape = any(ch.isdigit() for ch in raw) or raw.isupper() or ("_" in raw) or ("-" in raw)
        if has_bio_shape or len(raw) >= 4:
            found.setdefault(lower, raw)
    return found


def _infer_text_direction(text: str) -> str | None:
    lower = text.lower()
    has_up = any(term in lower for term in _UP_TERMS)
    has_down = any(term in lower for term in _DOWN_TERMS)
    if has_up and not has_down:
        return "up"
    if has_down and not has_up:
        return "down"
    return None


def _extract_table_directions(
    de_results: pd.DataFrame | None,
) -> tuple[dict[str, tuple[str, float, float]], list[str]]:
    """Dynamically extract significant feature directions and borderline calls from any omics/survival table."""
    if de_results is None or de_results.empty:
        return {}, []

    df = de_results.copy()
    feat_col = next(
        (
            c
            for c in ("gene_id", "gene", "feature", "protein", "metabolite", "pathway", "variable", "covariate", "term")
            if c in df.columns
        ),
        None,
    )
    if feat_col is not None:
        names = df[feat_col].astype(str).str.strip()
    else:
        names = df.index.astype(str).str.strip()

    p_col = next(
        (
            c
            for c in (
                "deseq2_padj",
                "padj",
                "mean_padj",
                "adj.P.Val",
                "fdr",
                "q_value",
                "qval",
                "pvals_adj",
                "p_val_adj",
                "pvalue",
                "p_value",
                "p",
            )
            if c in df.columns
        ),
        None,
    )
    lfc_col = next(
        (
            c
            for c in (
                "mean_logfc",
                "log2FoldChange",
                "deseq2_log2fc",
                "logFC",
                "log2fc",
                "log2_fc",
                "avg_log2FC",
                "diff",
                "effect_size",
                "coef",
                "log_hr",
            )
            if c in df.columns
        ),
        None,
    )
    hr_col = next((c for c in ("hr", "hazard_ratio", "exp(coef)") if c in df.columns), None)

    pvals = pd.to_numeric(df[p_col], errors="coerce") if p_col else pd.Series([math.nan] * len(df), index=df.index)
    if lfc_col:
        effects = pd.to_numeric(df[lfc_col], errors="coerce")
        is_hr = False
    elif hr_col:
        raw_hr = pd.to_numeric(df[hr_col], errors="coerce")
        effects = raw_hr.map(lambda v: math.log2(v) if pd.notna(v) and v > 0 else math.nan)
        is_hr = True
    else:
        return {}, []

    sig_directions: dict[str, tuple[str, float, float]] = {}
    borderline: list[str] = []
    eff_cutoff = 0.25 if is_hr else 1.0

    for idx_pos, feat_name in enumerate(names):
        if not feat_name or feat_name.lower() == "nan":
            continue
        eff = effects.iloc[idx_pos]
        pv = pvals.iloc[idx_pos]
        if pd.isna(eff) or pd.isna(pv) or not math.isfinite(float(eff)) or not math.isfinite(float(pv)):
            continue
        eff_f = float(eff)
        pv_f = float(pv)
        if 0.035 <= pv_f <= 0.050 or (not is_hr and 1.0 <= abs(eff_f) <= 1.15 and pv_f < 0.05):
            borderline.append(feat_name)
        if pv_f < 0.05 and abs(eff_f) >= eff_cutoff:
            sig_directions[feat_name.lower()] = ("up" if eff_f > 0 else "down", eff_f, pv_f)

    return sig_directions, list(dict.fromkeys(borderline))


class CriticAgent:
    """Deterministic scientific checks for study designs, multi-omics results, and verified scientific memories."""

    def review(
        self,
        session_id: str = "",
        contract: Any | None = None,
        claims: list[Any] | None = None,
        consensus_metrics: dict[str, Any] | None = None,
        de_results: pd.DataFrame | None = None,
        groups: dict[str, int] | None = None,
        memories: list[Any] | None = None,
    ) -> CriticReview:
        """Run full adversarial review suite and output CriticReview."""
        findings: list[CriticFinding] = []

        c_dict: dict[str, Any] = {}
        if contract is not None:
            if hasattr(contract, "to_dict"):
                c_dict = contract.to_dict()
            elif isinstance(contract, dict):
                c_dict = contract

        sid = session_id or c_dict.get("session_id", "")
        group_counts: dict[str, int] = groups or c_dict.get("groups") or {}
        min_reps = c_dict.get("minimum_replicates_per_group")

        raw_claims: list[dict[str, Any]] = []
        if claims:
            for cl in claims:
                if hasattr(cl, "to_dict"):
                    raw_claims.append(cl.to_dict())
                elif isinstance(cl, dict):
                    raw_claims.append(cl)

        # 1. Replicate Power & Sample Size Review
        all_counts = list(group_counts.values()) if group_counts else ([min_reps] if min_reps else [])
        if any(c < 2 for c in all_counts if c is not None):
            findings.append(
                CriticFinding(
                    severity="CRITICAL",
                    category="UNDERPOWERED_DESIGN",
                    target_gene_or_claim="Experimental Replicates",
                    description=(
                        f"Group sample size ({group_counts}) has n < 2 replicates. "
                        "Residual variance cannot be estimated, invalidating statistical dispersion modeling."
                    ),
                    recommendation="Acquire biological replicates (n >= 3) prior to differential testing.",
                )
            )
        elif any(c == 2 for c in all_counts if c is not None):
            findings.append(
                CriticFinding(
                    severity="HIGH",
                    category="UNDERPOWERED_DESIGN",
                    target_gene_or_claim="Biological Replication",
                    description=(
                        f"Sample size n=2 per condition ({group_counts}) is marginally powered. "
                        "SEQC benchmark establishes that n=2 incurs high risk of false discovery and unstable dispersion shrinkage."
                    ),
                    recommendation="Treat results as exploratory and require orthogonal experimental validation (RT-qPCR, targeted PRM/WB).",
                )
            )

        # 2. Dual-Engine Discordance Arbitration
        if consensus_metrics:
            jaccard = consensus_metrics.get("jaccard_index")
            overlap = f"{jaccard:.1%}" if jaccard is not None else "not applicable"
            status = str(consensus_metrics.get("arbitration_status", "HIGH_CONCORDANCE"))
            conflicts = int(consensus_metrics.get("direction_conflicts_count", 0))

            if status == "DISCORDANT_ARBITRATION_REQUIRED" or (jaccard is not None and jaccard < 0.60):
                findings.append(
                    CriticFinding(
                        severity="HIGH",
                        category="ENGINE_DISCORDANCE",
                        target_gene_or_claim="Cross-Engine Concordance",
                        description=(
                            f"Python and R exhibit low concordance (Jaccard index: {overlap}, status: {status}). "
                            "Significant algorithm-specific divergence detected."
                        ),
                        recommendation="Prioritize consensus high-confidence partition and withhold claims on discordant single-engine DEGs.",
                    )
                )
            elif conflicts > 0:
                findings.append(
                    CriticFinding(
                        severity="HIGH",
                        category="ENGINE_DISCORDANCE",
                        target_gene_or_claim="Directional Concordance",
                        description=f"{conflicts} features display conflicting effect directions across independent engines.",
                        recommendation="Exclude directionally conflicting features from downstream biological conclusions.",
                    )
                )
            elif status == "MODERATE_CONCORDANCE" or (jaccard is not None and 0.60 <= jaccard < 0.80):
                findings.append(
                    CriticFinding(
                        severity="MODERATE",
                        category="ENGINE_DISCORDANCE",
                        target_gene_or_claim="Cross-Engine Concordance",
                        description=(
                            f"Moderate cross-engine concordance observed (Jaccard index: {overlap}). "
                            "A subset of calls are engine-specific."
                        ),
                        recommendation="Explicitly report consensus high-confidence features separately from engine-specific hits.",
                    )
                )

        # 3. Dynamic Result Table Feature Extraction & Borderline Statistical Calls
        sig_table_dirs, borderline_features = _extract_table_directions(de_results)
        if borderline_features:
            findings.append(
                CriticFinding(
                    severity="LOW",
                    category="BORDERLINE_CALL",
                    target_gene_or_claim=f"Borderline calls: {', '.join(borderline_features[:4])}",
                    description=(
                        f"{len(borderline_features)} feature(s) lie near statistical decision cutoffs "
                        "(padj in [0.035, 0.05] or |log2FC| in [1.0, 1.15])."
                    ),
                    recommendation="Conduct sensitivity analysis across threshold cutoffs to verify rank stability.",
                )
            )

        # 4. Group Balance & Technical Confounding
        if len(group_counts) >= 2:
            counts_list = list(group_counts.values())
            max_c = max(counts_list)
            min_c = min(counts_list)
            if min_c > 0 and (max_c / min_c) >= 3.0:
                findings.append(
                    CriticFinding(
                        severity="MODERATE",
                        category="TECHNICAL_CONFOUND",
                        target_gene_or_claim="Sample Allocation Ratio",
                        description=(
                            f"Group sample counts are severely imbalanced ({group_counts}, ratio {max_c / min_c:.1f}:1), "
                            "potentially straining homoscedasticity assumptions."
                        ),
                        recommendation="Verify dispersion trend plots and consider permutation calibration.",
                    )
                )

        # 5. Dynamic Memory Concordance & Confounder Cross-Check (zero hardcoded gene lists)
        if memories:
            seen_contradictions: set[tuple[str, str]] = set()
            seen_confounders: set[str] = set()
            contract_covs = {str(c).lower() for c in (c_dict.get("covariates") or [])}
            if c_dict.get("subject_col"):
                contract_covs.add(str(c_dict["subject_col"]).lower())

            for mem in memories:
                m_dict = mem.to_dict() if hasattr(mem, "to_dict") else (mem if isinstance(mem, dict) else {})
                # Only approved memories act as authoritative contradiction/confounder benchmarks
                if "approved_by" in m_dict and not m_dict.get("approved_by"):
                    continue
                mem_id = str(m_dict.get("memory_id") or "mem")
                mem_stmt = str(m_dict.get("statement") or "")
                if not mem_stmt.strip():
                    continue
                mem_dir = _infer_text_direction(mem_stmt)
                mem_symbols = _extract_candidate_symbols(mem_stmt)

                # Also incorporate structured top_up / top_down from memory metadata if present
                mem_meta = m_dict.get("metadata") if isinstance(m_dict.get("metadata"), dict) else {}
                mem_eff = mem_meta.get("effect_summary") if isinstance(mem_meta.get("effect_summary"), dict) else {}
                mem_explicit_dirs: dict[str, str] = {}
                if isinstance(mem_eff.get("top_up"), str) and mem_eff["top_up"].strip():
                    sym = mem_eff["top_up"].strip()
                    mem_symbols[sym.lower()] = sym
                    mem_explicit_dirs[sym.lower()] = "up"
                if isinstance(mem_eff.get("top_down"), str) and mem_eff["top_down"].strip():
                    sym = mem_eff["top_down"].strip()
                    mem_symbols[sym.lower()] = sym
                    mem_explicit_dirs[sym.lower()] = "down"

                # 5a. Check dynamic result table features against approved memory
                for sym_lower, display_sym in mem_symbols.items():
                    expected_dir = mem_explicit_dirs.get(sym_lower) or mem_dir
                    if expected_dir and sym_lower in sig_table_dirs:
                        observed_dir, obs_eff, _ = sig_table_dirs[sym_lower]
                        if observed_dir != expected_dir and (mem_id, sym_lower) not in seen_contradictions:
                            seen_contradictions.add((mem_id, sym_lower))
                            findings.append(
                                CriticFinding(
                                    severity="HIGH",
                                    category="MEMORY_CONTRADICTION",
                                    target_gene_or_claim=f"Result table: '{display_sym}'",
                                    description=(
                                        f"Significant result for '{display_sym}' ({observed_dir}, effect={obs_eff:+.2f}) "
                                        f"conflicts with approved project memory ({mem_id}: '{mem_stmt[:80]}')."
                                    ),
                                    recommendation=(
                                        f"Verify contrast polarity, sample labels, or biological context difference for {display_sym}."
                                    ),
                                )
                            )

                # 5b. Check claim statements & claim effect_summary against approved memory
                for cl in raw_claims:
                    cid = str(cl.get("claim_id") or "CLAIM")
                    c_stmt = str(cl.get("statement") or "")
                    c_dir = _infer_text_direction(c_stmt)
                    c_symbols = _extract_candidate_symbols(c_stmt)
                    c_eff = cl.get("effect_summary") if isinstance(cl.get("effect_summary"), dict) else {}
                    c_explicit_dirs: dict[str, str] = {}
                    if isinstance(c_eff.get("top_up"), str) and c_eff["top_up"].strip():
                        s_up = c_eff["top_up"].strip()
                        c_symbols[s_up.lower()] = s_up
                        c_explicit_dirs[s_up.lower()] = "up"
                    if isinstance(c_eff.get("top_down"), str) and c_eff["top_down"].strip():
                        s_dn = c_eff["top_down"].strip()
                        c_symbols[s_dn.lower()] = s_dn
                        c_explicit_dirs[s_dn.lower()] = "down"

                    shared = set(mem_symbols.keys()) & set(c_symbols.keys())
                    for sym_lower in sorted(shared):
                        expected_dir = mem_explicit_dirs.get(sym_lower) or mem_dir
                        observed_dir = c_explicit_dirs.get(sym_lower) or c_dir
                        if (
                            expected_dir
                            and observed_dir
                            and expected_dir != observed_dir
                            and (mem_id, sym_lower) not in seen_contradictions
                        ):
                            seen_contradictions.add((mem_id, sym_lower))
                            display_sym = c_symbols.get(sym_lower) or mem_symbols[sym_lower]
                            findings.append(
                                CriticFinding(
                                    severity="HIGH",
                                    category="MEMORY_CONTRADICTION",
                                    target_gene_or_claim=f"{cid}: '{display_sym.upper()}'",
                                    description=(
                                        f"Claim '{cid}' asserts regulation direction conflicting with verified scientific memory "
                                        f"({mem_id}: '{mem_stmt[:70]}...')."
                                    ),
                                    recommendation=(
                                        f"Re-evaluate differential call or contrast sign for {display_sym.upper()} against verified prior "
                                        "or document context-specific biological divergence."
                                    ),
                                )
                            )

                # 5c. Check approved confounder / covariate procedural memories against contract covariates
                mem_lower = mem_stmt.lower()
                if c_dict:
                    adjusted_terms = {
                        *[str(x).lower() for x in contract_covs],
                        *[str(x).lower() for x in (c_dict.get("known_batches") or [])],
                        *([str(c_dict.get("subject_col")).lower()] if c_dict.get("subject_col") else []),
                    }
                    for conf_label, terms in _CONFOUNDER_KEYWORDS:
                        if conf_label in seen_confounders:
                            continue
                        if any(t in mem_lower for t in terms):
                            is_adjusted = any(any(t in adj or adj in t for t in terms) for adj in adjusted_terms if adj)
                            if not is_adjusted:
                                seen_confounders.add(conf_label)
                                findings.append(
                                    CriticFinding(
                                        severity="MODERATE",
                                        category="UNADJUSTED_MEMORY_CONFOUNDER",
                                        target_gene_or_claim=conf_label,
                                        description=(
                                            f"Approved project memory ({mem_id}) highlights '{conf_label}', "
                                            f"but current model covariates {sorted(adjusted_terms) or '[]'} do not adjust for it."
                                        ),
                                        recommendation=f"Include {conf_label} in model covariates or justify unadjusted estimation.",
                                    )
                                )

        # 6. Synthesize Verdict and Overall Risk Score
        sev_counts = {"CRITICAL": 0, "HIGH": 0, "MODERATE": 0, "LOW": 0}
        for f in findings:
            if f.severity in sev_counts:
                sev_counts[f.severity] += 1

        if sev_counts["CRITICAL"] > 0:
            verdict = CriticVerdict.MANDATORY_HUMAN_CHECKPOINT
            risk_score = min(0.98, 0.85 + 0.05 * sev_counts["CRITICAL"])
            summary = (
                f"Adversarial review flagged {sev_counts['CRITICAL']} CRITICAL finding(s). "
                "Analysis cannot proceed autonomously without human scientist intervention."
            )
        elif sev_counts["HIGH"] > 0:
            verdict = CriticVerdict.REVISE_REQUIRED
            risk_score = min(0.85, 0.60 + 0.08 * sev_counts["HIGH"])
            summary = (
                f"Adversarial review identified {sev_counts['HIGH']} HIGH severity challenge(s). "
                "Methodological or claim revision is required before finalization."
            )
        elif sev_counts["MODERATE"] > 0:
            verdict = CriticVerdict.APPROVED_WITH_WARNINGS
            risk_score = min(0.55, 0.30 + 0.07 * sev_counts["MODERATE"])
            summary = f"Adversarial review approved study design and claims with {sev_counts['MODERATE']} cautionary warning(s)."
        else:
            verdict = CriticVerdict.APPROVED
            risk_score = max(0.05, 0.05 * sev_counts["LOW"])
            outcome = f"{sev_counts['LOW']} LOW severity finding(s)" if findings else "no flagged findings"
            summary = (
                f"Adversarial review performed deterministic checks with {outcome}; "
                "this is not independent scientific peer review or validation of causal language."
            )

        return CriticReview(
            session_id=sid,
            verdict=verdict,
            summary=summary,
            findings=findings,
            risk_score=risk_score,
        )
