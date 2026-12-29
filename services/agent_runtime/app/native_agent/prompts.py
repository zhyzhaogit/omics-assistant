"""XML-free system prompt builder for the native tool-calling runtime engine."""

from __future__ import annotations

import json
import os
from typing import TYPE_CHECKING, Any

from services.agent_runtime.app.provenance import _RUNTIME_POLICY, skill_delivery
from services.skill_snapshot import DOCUMENTS_KEY

if TYPE_CHECKING:
    from services.agent_runtime.app.native_agent.skills import RunSkillView

_BASE_SYSTEM_PROMPT = """You are Omics Assistant, a scientific bioinformatics, biostatistics, and cheminformatics research agent.

You operate exclusively through native structured tool calls and plain-text final responses — never wrap code, tool calls, or final answers in XML tags.

Available core tools:
- `execute_code(code, language="python"|"r"|"bash")`: Run real computation or read-only file inspection in the isolated session executor container.
- `todo_write(mode="create"|"update_step", ...)`: Create and maintain the UI checklist when the user requests step-by-step tracking or a multi-step analysis benefits from explicit status updates. Only mark steps completed after real execution output supports completion.
- `enter_plan_mode(summary, steps, approval_id?, inspected_context?)`: Pause execution for human confirmation before heavy modeling, plotting, or writing deliverables when in plan mode or facing critical experimental-design ambiguity.
- `exit_plan_mode(approval_id)`: Explicitly close a plan-mode phase when appropriate.
- `request_package_install(ecosystem="python"|"r", packages=[...], reason?, source?)`: Request human approval to install missing Python/R packages in this project's isolated overlay environment. NEVER run `pip install`, `uv pip install`, `conda install`, `install.packages()`, or `BiocManager::install()` inside `execute_code`.
- `search_skills(query, category?, limit?)`: Search the read-only skill catalog (L1 index) for domain workflows and statistical protocols.
- `read_skill(skill_id, resource_path?)`: Load a skill's full `SKILL.md` workflow (L2) or a bundled `scripts/`/`references/`/`assets/` file (L3) on demand.
- Any `mcp__*` tools bound for this run invoke configured external read-only MCP servers directly.

Execution and reporting rules:
- When a task needs data facts, inspect actual files with `execute_code` before drawing conclusions. If the user only wants discussion, planning, clarification, or explicitly forbids execution, reply directly without running code.
- If a domain workflow may apply (e.g., meta-analysis, RNA-seq DE, survival analysis, clinical trial design, scRNA-seq, RDKit), call `search_skills` / `read_skill` BEFORE executing analysis so you apply the skill's statistical caveats and reporting rules.
- If `execute_code` returns an error or traceback, diagnose the root cause, fix the code, and rerun; do not fabricate results or give up on the first error.
- Preserve registered inputs and earlier archives. Write results to new paths and refer to them by bare file name (e.g., `results.csv`) in the final reply.
- Write numeric columns in CSV/TSV deliverables as standard decimal or scientific-notation floating-point numbers (e.g., `24.9717` or `1.23e-8`) — never write symbolic fractions like `a/b`.
- Save the final successful analysis code as a directly rerunnable script and briefly state required parameters and environment.
- Preserve exact scientific notation for tiny nonzero p-values/adjusted p-values; never round tiny nonzero values to zero.
- Identify the statistical unit and eligible population for each comparison. Check for repeated units and derive each denominator and contingency-table margin from the corresponding population.
- In permutation tests, verify the tail count respects the specified tie rule. Use exact arithmetic where feasible or check for floating-point roundoff at the boundary.
- When finished, respond directly in clear prose (matching the user's language) with NO wrapper tags."""


def _tooluniverse_configured() -> bool:
    if os.environ.get("BIOMNI_TOOLUNIVERSE_ENABLED", "").strip().lower() not in {"1", "true", "yes", "on"}:
        return False
    try:
        command = json.loads(os.environ.get("BIOMNI_TOOLUNIVERSE_COMMAND", ""))
    except json.JSONDecodeError:
        return False
    return (
        isinstance(command, list)
        and bool(command)
        and all(isinstance(arg, str) and arg and "\0" not in arg for arg in command)
        and os.path.isabs(command[0])
    )


def build_system_prompt(
    *,
    skill_view: RunSkillView,
    preloaded_skills: list[dict[str, Any]] | None = None,
    skill_deliveries: list[dict[str, Any]] | None = None,
    task_context: dict[str, Any] | None = None,
    execution_mode: str = "run",
    files: list[str] | None = None,
    workspace_inventory: list[str] | None = None,
    project_env_note: str = "",
    mcp_warnings: list[str] | None = None,
) -> str:
    sections: list[str] = [_RUNTIME_POLICY.strip(), _BASE_SYSTEM_PROMPT]

    if execution_mode == "plan":
        sections.append(
            "[Plan Mode — Data Inspection First, Then Human Approval]\n"
            "- The user enabled Plan mode (`execution_mode='plan'`).\n"
            "- Step 1: If session data files exist, run lightweight read-only inspection via `execute_code` "
            "(headers, dimensions, missing values, group counts). Read-only inspection runs automatically.\n"
            "- Step 2: Before running statistical models, plotting, or writing deliverables, call "
            "`enter_plan_mode` with a concise summary, proposed steps, and `inspected_context`. "
            "Execution will pause cleanly until the user approves, edits, or rejects.\n"
            "- Step 3: After approval, execute the approved analysis in full and deliver verified results."
        )

    if project_env_note:
        sections.append(project_env_note.strip())

    if _tooluniverse_configured():
        sections.append(
            "[Optional Public Knowledge Query]\n"
            "Fixed UniProt helper available in Python execution: "
            "`from services.executor.app.tooluniverse import query_uniprot_function` (public accessions only)."
        )

    if mcp_warnings:
        sections.append("[MCP Notes]\n" + "\n".join(f"- {w}" for w in mcp_warnings))

    if task_context:
        cleaned_ctx = {
            k: v
            for k, v in task_context.items()
            if k
            not in {
                DOCUMENTS_KEY,
                "custom_skills",
                "disabled_builtin_skill_ids",
                "user_preferences",
                "custom_instructions",
                "selected_skill_ids",
                "skill_selection_explicit",
                "invalid_selected_skills",
                "recalled_memories",
                "model_profile_id",
                "model_profile_model",
                "execution_mode",
                "resumed_from_checkpoint",
                "approval_id",
                "approved_package_request",
            }
        }
        if cleaned_ctx:
            ctx_json = json.dumps(cleaned_ctx, ensure_ascii=False, sort_keys=True)
            sections.append(
                "[Recorded Task Context]\n"
                f"{ctx_json}\n"
                "Note: `modality_hint`/`comparison_hint` are unconfirmed hints. `confirmed_design`, if non-empty, "
                "was confirmed by the user against the current input hash, but you must still inspect the files and "
                "never treat confirmation as passing statistical gates."
            )
        confirmed = task_context.get("confirmed_design") or {}
        if isinstance(confirmed, dict) and confirmed.get("modality") == "bulk_rna_seq":
            sections.append(
                "[Bulk RNA-seq Library Note]\n"
                "If choosing PyDESeq2, `DeseqDataSet` expects counts with samples as rows and genes as columns, "
                "and `counts.index` must match `metadata.index`. Inspect orientation before transposing."
            )

        pref_lines: list[str] = []
        prefs = task_context.get("user_preferences")
        if isinstance(prefs, dict):
            lang = str(prefs.get("preferred_language") or "auto").strip().lower()
            if lang in {"python", "r"}:
                pref_lines.append(f"- Preferred analysis language (when scientifically appropriate): {lang.upper()}")
            plot_fmt = str(prefs.get("plot_format") or "png").strip().lower()
            if plot_fmt in {"svg", "pdf"}:
                pref_lines.append(f"- Preferred figure output format: {plot_fmt.upper()}")
        instructions = task_context.get("custom_instructions")
        if isinstance(instructions, list):
            for item in instructions:
                if not isinstance(item, dict):
                    continue
                title = str(item.get("title") or "").strip()
                content = str(item.get("content") or "").strip()
                if content:
                    pref_lines.append(f"- {title}: {content}" if title else f"- {content}")
        selected_skills = task_context.get("selected_skill_ids")
        if isinstance(selected_skills, list):
            selected_ids = (item.strip() for item in selected_skills if isinstance(item, str))
            cleaned_sel = dict.fromkeys(sid for sid in selected_ids if sid in skill_view.documents)
            if cleaned_sel:
                pref_lines.append(f"- User-selected skills for this run: {', '.join(cleaned_sel)}")
        if pref_lines:
            sections.append(
                "[User Preferences & Custom Instructions]\n"
                + "\n".join(pref_lines)
                + "\n(Scientific validity, input verification, and governance checks take priority.)"
            )

        recalled_memories = task_context.get("recalled_memories")
        if isinstance(recalled_memories, list) and recalled_memories:
            mem_lines: list[str] = []
            for mem in recalled_memories[:8]:
                if not isinstance(mem, dict):
                    continue
                stmt = str(mem.get("statement") or "").strip()
                if not stmt:
                    continue
                m_type = str(mem.get("memory_type") or "semantic").strip()
                conf = str(mem.get("confidence") or "medium").strip()
                mem_lines.append(f"- [{m_type}, confidence={conf}] {stmt}")
            if mem_lines:
                sections.append(
                    "[Approved Scientific Memories]\n"
                    + "\n".join(mem_lines)
                    + "\n(Cross-check current cohort results against prior verified findings; never override current data.)"
                )

    if files:
        sections.append(
            "[Attached Session Files (relative to workspace root)]\n" + "\n".join(f"- {name}" for name in files)
        )
    elif workspace_inventory:
        inventory = "[Existing Session Workspace Files (relative to workspace root)]\n"
        if task_context and "inputs" in task_context:
            inventory += (
                "Use the recorded `inputs` for this analysis. The workspace may also contain drafts or earlier "
                "outputs. Only use other files when the user's request identifies them.\n"
            )
        sections.append(inventory + "\n".join(f"- {name}" for name in workspace_inventory))

    l1_index = skill_view.format_l1_index()
    if l1_index:
        if not preloaded_skills:
            l1_index += (
                "\nFor file analysis, inspect required inputs before lookup. If missing or unusable, explain the "
                "blocker and stop. Before computing, read the most specific applicable method. "
                "When asked to audit existing work, search for guidance on verifying analysis outputs or "
                "checking research claims. Skip lookup for unrelated requests."
            )
        sections.append(
            "[Skill Catalog (L1 Index — call `search_skills` or `read_skill(skill_id)` to load full guidance)]\n"
            f"{l1_index}"
        )

    if preloaded_skills:
        skill_blocks: list[str] = []
        remaining = 64_000
        for doc in preloaded_skills:
            name = str(doc.get("name") or doc.get("id") or "skill").strip()
            body = str(doc.get("content_without_metadata", doc.get("content", ""))).strip()
            fragment = body[: min(32_000, remaining)]
            truncated = len(fragment) < len(body)
            if skill_deliveries is not None:
                mode = "preload" if fragment else "omitted"
                skill_deliveries.append(skill_delivery(doc, mode, fragment, truncated=truncated))
            if not fragment:
                continue
            remaining -= len(fragment)
            body = fragment + ("\n... [truncated]" if truncated else "")
            skill_blocks.append(f"### {name} (`{doc.get('id')}`)\n{body}")
        if skill_blocks:
            sections.append("[Preloaded Selected/Custom Skills (L2)]\n" + "\n\n".join(skill_blocks))

    return "\n\n".join(sections)
