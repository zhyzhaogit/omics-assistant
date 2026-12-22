"""Scientific Research Dossier Exporter for BioMesh v2.0."""

from __future__ import annotations

import hashlib
import html
import io
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import zipfile

from biomni.report.models import ScientificReport, ScientistSignoff


def _format_markdown_inline(text: str) -> str:
    """Escape HTML and format basic inline markdown (bold, code, links)."""
    escaped = html.escape(text)
    # Inline code
    escaped = re.sub(r"`([^`]+)`", r'<code class="inline-code">\1</code>', escaped)
    # Bold
    escaped = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escaped)
    # Italic
    escaped = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", escaped)
    return escaped


def markdown_to_academic_html(
    title: str,
    markdown_content: str,
    session_id: str,
    signoff: ScientistSignoff | dict[str, Any] | None = None,
    included_files: list[dict[str, Any]] | None = None,
) -> str:
    """Render publication-grade offline HTML with embedded academic print stylesheet."""
    lines = markdown_content.splitlines()
    body_html_parts: list[str] = []

    in_table = False
    table_header_done = False
    in_list = False
    in_blockquote = False

    def close_table_if_needed():
        nonlocal in_table, table_header_done
        if in_table:
            body_html_parts.append("</tbody></table></div>")
            in_table = False
            table_header_done = False

    def close_list_if_needed():
        nonlocal in_list
        if in_list:
            body_html_parts.append("</ul>")
            in_list = False

    def close_blockquote_if_needed():
        nonlocal in_blockquote
        if in_blockquote:
            body_html_parts.append("</blockquote>")
            in_blockquote = False

    for line in lines:
        stripped = line.strip()

        # Table rows
        if stripped.startswith("|") and stripped.endswith("|"):
            close_list_if_needed()
            close_blockquote_if_needed()
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            # Check if this is a separator row like | :--- | :--- |
            if all(re.match(r"^:?-+:?$", c) for c in cells):
                table_header_done = True
                body_html_parts.append("</thead><tbody>")
                continue

            if not in_table:
                in_table = True
                table_header_done = False
                body_html_parts.append('<div class="table-container"><table class="academic-table"><thead><tr>')
                for cell in cells:
                    body_html_parts.append(f"<th>{_format_markdown_inline(cell)}</th>")
                body_html_parts.append("</tr>")
            elif not table_header_done:
                body_html_parts.append("<tr>")
                for cell in cells:
                    body_html_parts.append(f"<th>{_format_markdown_inline(cell)}</th>")
                body_html_parts.append("</tr>")
            else:
                body_html_parts.append("<tr>")
                for cell in cells:
                    body_html_parts.append(f"<td>{_format_markdown_inline(cell)}</td>")
                body_html_parts.append("</tr>")
            continue
        else:
            close_table_if_needed()

        # Blockquote
        if stripped.startswith(">"):
            close_list_if_needed()
            content = stripped.lstrip(">").strip()
            if not in_blockquote:
                in_blockquote = True
                body_html_parts.append('<blockquote class="academic-quote">')
            body_html_parts.append(f"<p>{_format_markdown_inline(content)}</p>")
            continue
        else:
            close_blockquote_if_needed()

        # Lists
        if stripped.startswith("- "):
            item = stripped[2:].strip()
            if not in_list:
                in_list = True
                body_html_parts.append('<ul class="academic-list">')
            body_html_parts.append(f"<li>{_format_markdown_inline(item)}</li>")
            continue
        else:
            close_list_if_needed()

        # Headings
        if stripped.startswith("### "):
            body_html_parts.append(f'<h3 class="section-h3">{_format_markdown_inline(stripped[4:])}</h3>')
            continue
        if stripped.startswith("## "):
            body_html_parts.append(f'<h2 class="section-h2">{_format_markdown_inline(stripped[3:])}</h2>')
            continue
        if stripped.startswith("# "):
            body_html_parts.append(f'<h1 class="report-title">{_format_markdown_inline(stripped[2:])}</h1>')
            continue

        # Horizontal rule
        if stripped in ("---", "***", "___"):
            body_html_parts.append('<hr class="divider"/>')
            continue

        # Empty lines
        if not stripped:
            continue

        # Regular paragraphs
        body_html_parts.append(f'<p class="academic-paragraph">{_format_markdown_inline(stripped)}</p>')

    close_table_if_needed()
    close_list_if_needed()
    close_blockquote_if_needed()

    rendered_body = "\n".join(body_html_parts)

    # Prepare sign-off box HTML if signoff exists
    signoff_html = ""
    so_dict = signoff.to_dict() if hasattr(signoff, "to_dict") else (signoff or {})
    if so_dict and so_dict.get("signer_name"):
        signer_name = html.escape(str(so_dict.get("signer_name", "")))
        signer_role = html.escape(str(so_dict.get("signer_role", "Principal Investigator")))
        decision = html.escape(str(so_dict.get("decision", "APPROVED_FOR_PUBLICATION")))
        signed_at = html.escape(str(so_dict.get("signed_at", "")))
        notes = html.escape(str(so_dict.get("review_notes") or "No review notes recorded."))
        sig_hash = html.escape(str(so_dict.get("signature_hash", "")))

        signoff_html = f"""
        <div class="signoff-certificate">
            <div class="signoff-header">
                <div class="stamp-badge">
                    <svg class="check-icon" viewBox="0 0 20 20" fill="currentColor"><path fill-rule="evenodd" d="M16.707 5.293a1 1 0 010 1.414l-8 8a1 1 0 01-1.414 0l-4-4a1 1 0 011.414-1.414L8 12.586l7.293-7.293a1 1 0 011.414 0z" clip-rule="evenodd"></path></svg>
                    <span>HUMAN SIGN-OFF RECORDED</span>
                </div>
                <div class="signoff-meta">
                    <strong>{signer_name}</strong> ({signer_role}) · <em>{signed_at}</em>
                </div>
            </div>
            <div class="signoff-body">
                <div class="signoff-status">
                    <span class="decision-tag">{decision}</span>
                </div>
                <div class="signoff-quote">&ldquo;{notes}&rdquo;</div>
                <div class="signoff-hash">
                    <span class="hash-label">Cryptographic Sign-off Hash (SHA-256):</span>
                    <code>{sig_hash}</code>
                </div>
            </div>
        </div>
        """

    # Prepare Included Files Inventory HTML
    files_inventory_html = ""
    if included_files:
        rows = []
        for f in included_files:
            fn = html.escape(f.get("path", ""))
            sz = html.escape(f.get("size_str", ""))
            sh = html.escape(f.get("sha256", ""))
            desc = html.escape(f.get("description", ""))
            rows.append(f"""
            <tr>
                <td class="font-mono"><strong>{fn}</strong></td>
                <td>{sz}</td>
                <td>{desc}</td>
                <td class="font-mono hash-cell" title="{sh}">{sh[:12]}...{sh[-8:]}</td>
            </tr>
            """)
        tbody = "".join(rows)
        files_inventory_html = f"""
        <div class="inventory-section">
            <h2 class="section-h2">附录: 科研卷宗文件清单与 SHA-256 完整性 (Dossier File Inventory)</h2>
            <p class="academic-paragraph">本科研卷宗包含以下衍生数据分析与验证文件，全部文件均已计算数字哈希防伪清单（详见 <code>CHECKSUMS_SHA256.txt</code>）：</p>
            <div class="table-container">
                <table class="academic-table">
                    <thead>
                        <tr>
                            <th>相对路径 (Path)</th>
                            <th>大小 (Size)</th>
                            <th>数据属性与用途 (Description)</th>
                            <th>SHA-256 校验和 (Checksum)</th>
                        </tr>
                    </thead>
                    <tbody>
                        {tbody}
                    </tbody>
                </table>
            </div>
        </div>
        """

    full_html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{html.escape(title)} - Omics Assistant Research Dossier</title>
    <style>
        :root {{
            --bg-color: #F7F8F5;
            --surface-color: #FCFDFB;
            --surface-subtle: #EFF2EC;
            --text-primary: #192829;
            --text-secondary: #34484A;
            --text-muted: #5A6E70;
            --border-color: #CBD4D3;
            --primary-accent: #0E5A4D;
            --primary-soft: #E0EFEA;
            --seal-accent: #B26A10;
            --seal-surface: #FDF4E3;
            --seal-border: #E5C18A;
            --font-sans: "Inter", "PingFang SC", "Microsoft YaHei", system-ui, -apple-system, sans-serif;
            --font-serif: "Newsreader", "Noto Serif SC", Georgia, serif;
            --font-mono: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
        }}
        * {{
            box-sizing: border-box;
            margin: 0;
            padding: 0;
        }}
        body {{
            background-color: var(--bg-color);
            color: var(--text-primary);
            font-family: var(--font-sans);
            font-size: 15px;
            line-height: 1.7;
            padding: 40px 20px;
        }}
        .report-page {{
            max-width: 920px;
            margin: 0 auto;
            background: var(--surface-color);
            border: 1px solid var(--border-color);
            border-radius: 14px;
            box-shadow: 0 4px 24px -4px rgba(14, 90, 77, 0.06);
            padding: 52px 60px;
        }}
        .top-toolbar {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            border-bottom: 1px solid var(--border-color);
            padding-bottom: 16px;
            margin-bottom: 32px;
        }}
        .badge-protocol {{
            display: inline-flex;
            align-items: center;
            gap: 8px;
            background: var(--primary-soft);
            color: var(--primary-accent);
            border: 1px solid #B7D8CE;
            border-radius: 9999px;
            padding: 5px 14px;
            font-size: 12px;
            font-weight: 600;
            letter-spacing: 0.02em;
        }}
        .print-btn {{
            display: inline-flex;
            align-items: center;
            gap: 6px;
            background: var(--surface-color);
            color: var(--text-primary);
            border: 1px solid var(--border-color);
            border-radius: 8px;
            padding: 6px 14px;
            font-size: 13px;
            font-weight: 500;
            cursor: pointer;
            transition: all 0.15s;
        }}
        .print-btn:hover {{
            background: var(--surface-subtle);
            color: var(--primary-accent);
        }}
        .report-title {{
            font-family: var(--font-serif);
            font-size: 27px;
            font-weight: 600;
            line-height: 1.32;
            color: var(--text-primary);
            margin-bottom: 20px;
            letter-spacing: -0.015em;
        }}
        .section-h2 {{
            font-family: var(--font-serif);
            font-size: 19.5px;
            font-weight: 600;
            color: var(--text-primary);
            margin-top: 36px;
            margin-bottom: 14px;
            padding-bottom: 6px;
            border-bottom: 1px solid var(--border-color);
        }}
        .section-h3 {{
            font-size: 16px;
            font-weight: 600;
            color: var(--primary-accent);
            margin-top: 24px;
            margin-bottom: 10px;
        }}
        .academic-paragraph {{
            margin-bottom: 14px;
            color: var(--text-secondary);
            text-align: justify;
        }}
        .academic-quote {{
            background: var(--surface-subtle);
            border-left: 3px solid var(--primary-accent);
            padding: 12px 18px;
            margin: 18px 0;
            border-radius: 0 8px 8px 0;
            font-size: 14px;
            color: var(--text-secondary);
        }}
        .academic-list {{
            margin-left: 20px;
            margin-bottom: 16px;
            color: var(--text-secondary);
        }}
        .academic-list li {{
            margin-bottom: 6px;
        }}
        .divider {{
            border: 0;
            height: 1px;
            background: var(--border-color);
            margin: 32px 0;
        }}
        .inline-code {{
            font-family: var(--font-mono);
            font-size: 0.88em;
            background: var(--surface-subtle);
            color: var(--text-primary);
            padding: 2px 6px;
            border-radius: 4px;
            border: 1px solid var(--border-color);
        }}
        .table-container {{
            overflow-x: auto;
            margin: 20px 0;
            border-radius: 8px;
        }}
        .academic-table {{
            width: 100%;
            border-collapse: collapse;
            font-size: 13.5px;
            border-top: 2px solid var(--primary-accent);
            border-bottom: 2px solid var(--primary-accent);
        }}
        .academic-table th {{
            border-bottom: 1px solid var(--border-color);
            padding: 10px 12px;
            font-weight: 600;
            text-align: left;
            color: var(--text-primary);
            background-color: var(--surface-subtle);
        }}
        .academic-table td {{
            padding: 9px 12px;
            border-bottom: 1px solid #E5EAE8;
            color: var(--text-secondary);
        }}
        .academic-table tr:hover td {{
            background-color: var(--surface-subtle);
        }}
        .font-mono {{
            font-family: var(--font-mono);
            font-size: 12px;
        }}
        .hash-cell {{
            color: var(--text-muted);
            cursor: pointer;
        }}
        .signoff-certificate {{
            margin: 32px 0;
            background: var(--seal-surface);
            border: 1px solid var(--seal-border);
            border-left: 4px solid var(--seal-accent);
            border-radius: 10px;
            padding: 20px 24px;
        }}
        .signoff-header {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 8px;
            margin-bottom: 12px;
        }}
        .stamp-badge {{
            display: inline-flex;
            align-items: center;
            gap: 6px;
            color: var(--seal-accent);
            font-weight: 700;
            font-size: 12px;
            letter-spacing: 0.05em;
        }}
        .stamp-badge .check-icon {{
            width: 16px;
            height: 16px;
        }}
        .decision-tag {{
            display: inline-block;
            background: var(--primary-soft);
            color: var(--primary-accent);
            border: 1px solid #B7D8CE;
            padding: 2px 10px;
            border-radius: 999px;
            font-size: 12px;
            font-weight: 600;
            margin-bottom: 8px;
        }}
        .signoff-quote {{
            font-style: italic;
            color: var(--text-secondary);
            margin-bottom: 12px;
            font-size: 14px;
        }}
        .signoff-hash {{
            font-size: 11px;
            color: var(--text-muted);
        }}
        .signoff-hash code {{
            font-family: var(--font-mono);
            background: var(--surface-color);
            padding: 2px 8px;
            border-radius: 4px;
            border: 1px solid var(--seal-border);
            color: var(--primary-accent);
        }}
        .footer-note {{
            margin-top: 48px;
            padding-top: 20px;
            border-top: 1px solid var(--border-color);
            font-size: 12px;
            color: var(--text-muted);
            display: flex;
            justify-content: space-between;
            align-items: center;
        }}
        @media print {{
            body {{
                background: white;
                padding: 0;
            }}
            .report-page {{
                box-shadow: none;
                border: none;
                padding: 0;
                max-width: 100%;
            }}
            .top-toolbar, .print-btn {{
                display: none !important;
            }}
            .section-h2 {{
                page-break-after: avoid;
            }}
            .table-container, .signoff-certificate {{
                page-break-inside: avoid;
            }}
        }}
    </style>
</head>
<body>
    <div class="report-page">
        <div class="top-toolbar">
            <div class="badge-protocol">
                <svg width="14" height="14" viewBox="0 0 64 64" fill="none"><rect x="3" y="3" width="58" height="58" rx="15" fill="#0E5A4D"/><path d="M19 18C29 18 37 24.5 37 32C37 39.5 29 46 19 46" stroke="#F7F8F5" stroke-width="5" stroke-linecap="round"/><path d="M45 18C35 18 27 24.5 27 32C27 39.5 35 46 45 46" stroke="#BFE5DC" stroke-width="4.5" stroke-linecap="round"/><circle cx="32" cy="32" r="6" fill="#E09B3D"/></svg>
                <span>Omics Assistant Research Dossier</span>
            </div>
            <button class="print-btn" onclick="window.print()">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M6 9V2h12v7M6 18H4a2 2 0 01-2-2v-5a2 2 0 012-2h16a2 2 0 012 2v5a2 2 0 01-2 2h-2M6 14h12v8H6z"/></svg>
                <span>打印或存为 PDF</span>
            </button>
        </div>

        {signoff_html}

        {rendered_body}

        {files_inventory_html}

        <div class="footer-note">
            <span>Omics Assistant · Generated Session: <code>{session_id}</code></span>
            <span>组学助手 · Reproducible Research Dossier</span>
        </div>
    </div>
</body>
</html>
"""
    return full_html


class ResearchDossierExporter:
    """Export a checksummed ZIP dossier from recorded session artifacts."""

    EXCLUDED_PATTERNS = {
        r"^\.",
        r"^__pycache__",
        r"\.pyc$",
        r"\.sock$",
        r"\.lock$",
        r"^dossier.*\.zip$",
    }

    FILE_DESCRIPTIONS = {
        "consensus_de_results.csv": "双引擎 (PyDESeq2 + edgeR) 差异表达仲裁一致性结果总表",
        "de_results.csv": "PyDESeq2 差异表达分析结果全表",
        "edger_de_results.csv": "edgeR 差异表达分析结果全表",
        "sample_qc.csv": "样本建库深度与比对质控指标表",
        "paired_exploratory_results.csv": "配对设计 (Donor-Paired) 探索性分析结果",
        "consensus_metrics.json": "多引擎一致性 Jaccard 系数与 Pearson 相关性指标",
        "analysis_summary.json": "转录组分析流水线结构化执行统计摘要",
        "verified_refseq_mrna.json": "NCBI RefSeq 权威转录本及验证引物设计靶标清单",
        "WETLAB_QPCR_PRIMERS.csv": "湿实验 RT-qPCR 分子验证引物序列与订购清单",
        "WETLAB_QPCR_SOP.md": "湿实验 RT-qPCR 标准操作规程 (SOP) 与 Master Mix 配液体系",
        "academic_brief.md": "多组学核心学术发现简要通报",
        "ecm_key_genes_paired_log2cpm.csv": "细胞外基质 (ECM) 关键受调靶点标准化 Log2CPM 表达矩阵",
    }

    def _render_wetlab_assets(
        self,
        val_data: dict[str, Any] | None,
        workspace_dir: Path,
    ) -> tuple[str, str]:
        targets = None
        if isinstance(val_data, dict) and isinstance(val_data.get("targets"), list) and val_data["targets"]:
            targets = val_data["targets"]
        elif isinstance(val_data, list) and val_data:
            targets = val_data

        if not targets:
            raise ValueError("No recorded validation primer targets")

        # Build CSV
        csv_lines = [
            "Gene,Direction,Primer_Name,Sequence_5_to_3,Length_bp,Tm_C,GC_Percent,GC_Clamp,Amplicon_Size_bp,Exon_Junction_Spanning,Recommended_Annealing_Tm,RefSeq_Accession,Synthesis_Scale,Purification,Regulation,Biological_Role"
        ]
        for t in targets:
            gene = t.get("gene", "")
            reg = t.get("regulation", "")
            role = (t.get("role") or "").replace('"', '""')
            refseq = t.get("refseq_accession", "")
            amp = t.get("amplicon_size", 100)
            spanning = "YES" if t.get("exon_junction_spanning") else "NO"
            ann_tm = t.get("recommended_annealing_temp", 60.0)

            fwd = t.get("forward_primer", {})
            f_name = fwd.get("name", f"{gene}-qF")
            f_seq = fwd.get("sequence", "")
            f_len = fwd.get("length", len(f_seq))
            f_tm = fwd.get("tm", 60.0)
            f_gc = fwd.get("gc_percent", 50.0)
            f_clamp = "YES" if fwd.get("gc_clamp") else "NO"
            csv_lines.append(
                f'{gene},Forward,{f_name},{f_seq},{f_len},{f_tm},{f_gc},{f_clamp},{amp},{spanning},{ann_tm},{refseq},25nmol,DESALT,{reg},"{role}"'
            )

            rev = t.get("reverse_primer", {})
            r_name = rev.get("name", f"{gene}-qR")
            r_seq = rev.get("sequence", "")
            r_len = rev.get("length", len(r_seq))
            r_tm = rev.get("tm", 60.0)
            r_gc = rev.get("gc_percent", 50.0)
            r_clamp = "YES" if rev.get("gc_clamp") else "NO"
            csv_lines.append(
                f'{gene},Reverse,{r_name},{r_seq},{r_len},{r_tm},{r_gc},{r_clamp},{amp},{spanning},{ann_tm},{refseq},25nmol,DESALT,{reg},"{role}"'
            )

        primers_csv = "\n".join(csv_lines) + "\n"

        # Build SOP Markdown
        table_rows = []
        for t in targets:
            gene = t.get("gene", "")
            reg_label = (
                "上调 (Up)"
                if t.get("regulation") == "up"
                else ("下调 (Down)" if t.get("regulation") == "down" else "内参 (Ref)")
            )
            f_seq = t.get("forward_primer", {}).get("sequence", "")
            r_seq = t.get("reverse_primer", {}).get("sequence", "")
            amp = f"{t.get('amplicon_size', 100)} bp"
            span = "跨外显子连接 (Junction)" if t.get("exon_junction_spanning") else "单外显子"
            acc = t.get("refseq_accession", "")
            table_rows.append(f"| **{gene}** | {reg_label} | `{f_seq}`<br>`{r_seq}` | {amp} | {span} | `{acc}` |")

        joined_rows = "\n".join(table_rows)
        sop_md = f"""# 湿实验 RT-qPCR 分子验证标准操作规程 (SOP) 与体系配制指南

> **BioMesh v2.0 Wet-Lab Validation Protocol**  
> **适用范围**：高通量差异表达基因 (DEG) 真实试管反转录荧光定量 PCR 验证。

---

## 1. 核心候选验证靶点与引物清单 (Primer Specifications)

| 靶标基因 | 调控方向 | 引物序列 (Fwd / Rev 5'->3') | 扩增子 | 剪接跨度 | NCBI RefSeq |
| :--- | :---: | :--- | :---: | :--- | :--- |
{joined_rows}

---

## 2. 引物合成与订购规范 (Synthesis & Reconstitution)
1. **订购参数建议**：
   - 合成规格：25 nmol 干粉；
   - 纯化方式：脱盐 (Desalt) 或 PAGE 纯化；
   - 储存条件：收到引物干粉后，12,000 rpm 离心 2 分钟，加入无核酸酶超纯水 (Nuclease-free water) 溶解配制为 **100 μM 储存母液**，-20°C 避光保存。
2. **工作液配制**：
   - 实验前稀释为 **10 μM 工作液** (1:10 稀释)；
   - 避免反复冻融（分装建议每次实验取用 1 管）。

---

## 3. RT-qPCR 反应体系 (20 μL SYBR Green Reaction Setup)

每个反应孔（96孔板/384孔板）的配液体系如下：

| 组分 (Components) | 单孔体积 (1 Well) | 终浓度 (Final Conc.) | 说明 |
| :--- | :--- | :--- | :--- |
| **2× SYBR Green qPCR Master Mix** | 10.0 μL | 1× | 包含热启动 Taq 酶与 dNTPs |
| **Forward Primer (10 μM)** | 0.8 μL | 400 nM | 正向扩增引物 |
| **Reverse Primer (10 μM)** | 0.8 μL | 400 nM | 反向扩增引物 |
| **cDNA 模板 (1:5 ~ 1:10 稀释)** | 2.0 μL | ~10-50 ng | 建议取反转录产物稀释液 |
| **Nuclease-free Water** | 6.4 μL | - | 补足体系至 20.0 μL |
| **总体积 (Total Volume)** | **20.0 μL** | - | - |

> **移液提示**：进行批量样本加样时，建议计算 $N + 10%$ 移液损耗余量，先配制 Master Mix 预混液，再分装至反应管/孔板。
> 每组生物学样本必须设置 3 个技术复孔 (Triplicates)，并设置无模板阴性对照 (NTC)。

---

## 4. 热循环扩增程序 (Thermal Cycling Protocol)

1. **预变性 (Stage 1)**: 95°C，30 秒（充分激活热启动 Taq 酶，变性双链 cDNA）；
2. **PCR 扩增循环 (Stage 2, 40 次循环)**:
   - 变性：95°C，5 秒；
   - 退火/延伸：60°C，30 秒（实时采集荧光信号，SYBR/FAM 通道）；
3. **熔解曲线分析 (Stage 3, Dissociation Curve)**:
   - 95°C 15 秒 -> 60°C 1 分钟 -> 95°C（升温速率 0.05°C/s 连续检测荧光）。

---

## 5. 相对定量计算与质控准则 (Data Analysis & QC)

- **相对表达计算**：采用 Livak $2^{{-\\Delta\\Delta C_T}}$ 模型：
  - $\\Delta C_T = C_{{T(\\text{{Target}})}} - C_{{T(\\text{{GAPDH / ACTB}})}}$
  - $\\Delta\\Delta C_T = \\Delta C_{{T(\\text{{Treated}})}} - \\Delta C_{{T(\\text{{Control}})}}$
  - $\\text{{Fold Change}} = 2^{{-\\Delta\\Delta C_T}}$
- **合格标准**：
  - 熔解曲线具有单一陡峭主峰，无引物二聚体（80°C 以下杂峰）；
  - NTC 对照孔未检出 (ND) 或 $C_T > 35$；
  - 复孔间 $C_T$ 标准差 $SD < 0.25$。
"""
        return primers_csv, sop_md

    def _should_include_file(self, relative_path: Path) -> bool:
        """Check if file should be included in data directory."""
        path_str = relative_path.as_posix()
        for pat in self.EXCLUDED_PATTERNS:
            if re.search(pat, path_str):
                return False
        # Only include reasonable extensions
        if relative_path.suffix.lower() not in {".csv", ".tsv", ".json", ".md", ".txt", ".png", ".jpg", ".svg", ".pdf"}:
            return False
        return True

    def build_dossier_zip(
        self,
        session_id: str,
        workspace_dir: Path,
        report: ScientificReport,
        storage_metadata: dict[str, Any] | None = None,
    ) -> bytes:
        """Construct a checksummed ZIP dossier as in-memory bytes."""
        buffer = io.BytesIO()
        storage_meta = storage_metadata or {}
        signoff = report.signoff or storage_meta.get("signoff")

        # Collect workspace files to bundle
        included_files_info: list[dict[str, Any]] = []
        file_bytes_map: dict[str, bytes] = {}

        if workspace_dir.is_dir():
            for p in sorted(workspace_dir.rglob("*")):
                if p.is_file():
                    rel = p.relative_to(workspace_dir)
                    if self._should_include_file(rel):
                        try:
                            content = p.read_bytes()
                            # Limit single file to 50MB for zip sanity
                            if len(content) <= 50 * 1024 * 1024:
                                zip_target_path = f"data/{rel.as_posix()}"
                                file_bytes_map[zip_target_path] = content
                                sz_str = (
                                    f"{len(content) / 1024:.1f} KB"
                                    if len(content) < 1024 * 1024
                                    else f"{len(content) / (1024 * 1024):.2f} MB"
                                )
                                sha = hashlib.sha256(content).hexdigest()
                                desc = self.FILE_DESCRIPTIONS.get(rel.name, f"科研数据文件 ({rel.suffix})")
                                included_files_info.append(
                                    {
                                        "path": zip_target_path,
                                        "size_bytes": len(content),
                                        "size_str": sz_str,
                                        "sha256": sha,
                                        "description": desc,
                                    }
                                )
                        except Exception:
                            continue

        # Derive wet-lab files only from primer targets recorded for this session.
        val_data = storage_meta.get("validation_primers")
        has_primer_targets = isinstance(val_data, dict) and bool(val_data.get("targets"))

        if has_primer_targets and "data/WETLAB_QPCR_PRIMERS.csv" not in file_bytes_map:
            try:
                primers_csv, sop_md = self._render_wetlab_assets(val_data, workspace_dir)
                p_bytes = primers_csv.encode("utf-8")
                file_bytes_map["data/WETLAB_QPCR_PRIMERS.csv"] = p_bytes
                included_files_info.append(
                    {
                        "path": "data/WETLAB_QPCR_PRIMERS.csv",
                        "size_bytes": len(p_bytes),
                        "size_str": f"{len(p_bytes) / 1024:.1f} KB",
                        "sha256": hashlib.sha256(p_bytes).hexdigest(),
                        "description": self.FILE_DESCRIPTIONS.get(
                            "WETLAB_QPCR_PRIMERS.csv", "湿实验 RT-qPCR 引物订购清单"
                        ),
                    }
                )

                s_bytes = sop_md.encode("utf-8")
                file_bytes_map["data/WETLAB_QPCR_SOP.md"] = s_bytes
                included_files_info.append(
                    {
                        "path": "data/WETLAB_QPCR_SOP.md",
                        "size_bytes": len(s_bytes),
                        "size_str": f"{len(s_bytes) / 1024:.1f} KB",
                        "sha256": hashlib.sha256(s_bytes).hexdigest(),
                        "description": self.FILE_DESCRIPTIONS.get(
                            "WETLAB_QPCR_SOP.md", "湿实验 RT-qPCR SOP 与配液体系"
                        ),
                    }
                )
            except Exception:
                pass

        # Generate REPORT.html
        html_content = markdown_to_academic_html(
            title=report.title or f"Scientific Investigation Report ({session_id})",
            markdown_content=report.markdown_content,
            session_id=session_id,
            signoff=signoff,
            included_files=included_files_info,
        )
        html_bytes = html_content.encode("utf-8")
        file_bytes_map["REPORT.html"] = html_bytes

        # Generate REPORT.md
        md_bytes = report.markdown_content.encode("utf-8")
        file_bytes_map["REPORT.md"] = md_bytes

        # Generate METADATA.json
        metadata_dict = {
            "dossier_version": "2.0",
            "session_id": session_id,
            "title": report.title,
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "signoff": signoff.to_dict() if hasattr(signoff, "to_dict") else signoff,
            "contract": storage_meta.get("contract"),
            "dataset_manifest": storage_meta.get("manifest"),
            "validation_results": storage_meta.get("validation_results"),
            "consensus_metrics": storage_meta.get("consensus_metrics"),
            "files_included": [
                {
                    "path": f["path"],
                    "size_bytes": f["size_bytes"],
                    "sha256": f["sha256"],
                }
                for f in included_files_info
            ]
            + [
                {
                    "path": "REPORT.html",
                    "size_bytes": len(html_bytes),
                    "sha256": hashlib.sha256(html_bytes).hexdigest(),
                },
                {"path": "REPORT.md", "size_bytes": len(md_bytes), "sha256": hashlib.sha256(md_bytes).hexdigest()},
            ],
        }
        meta_bytes = json.dumps(metadata_dict, indent=2, ensure_ascii=False).encode("utf-8")
        file_bytes_map["METADATA.json"] = meta_bytes

        # Generate CHECKSUMS_SHA256.txt for all files in file_bytes_map
        checksum_lines = []
        for file_path in sorted(file_bytes_map.keys()):
            data = file_bytes_map[file_path]
            h = hashlib.sha256(data).hexdigest()
            checksum_lines.append(f"{h}  {file_path}")
        checksum_text = "\n".join(checksum_lines) + "\n"
        file_bytes_map["CHECKSUMS_SHA256.txt"] = checksum_text.encode("utf-8")

        # Write to ZIP
        with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for file_path, data in sorted(file_bytes_map.items()):
                zf.writestr(file_path, data)

        return buffer.getvalue()
