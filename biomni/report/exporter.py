"""Scientific Research Dossier HTML Exporter for Omics Assistant."""

from __future__ import annotations

import html
import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from biomni.report.models import ScientistSignoff


def _format_file_size(size_bytes: Any) -> str:
    if isinstance(size_bytes, bool) or not isinstance(size_bytes, (int, float)) or size_bytes < 0:
        return "—"
    if size_bytes >= 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.1f} MB"
    if size_bytes >= 1024:
        return f"{size_bytes / 1024:.1f} KB"
    return f"{int(size_bytes)} B"


def _infer_file_description(rel_path: str) -> str:
    lower = rel_path.lower()
    if lower == "environment_lock.json":
        return "可复现运行环境与依赖锁定清单 (Environment & Package Lock)"
    if lower == "report.md":
        return "科学调查报告 Markdown 源稿 (Report Markdown Source)"
    if lower.endswith((".csv", ".tsv")):
        return "衍生组学统计结果表 (Tabular Statistical Result)"
    if lower.endswith((".png", ".svg", ".pdf", ".jpg", ".jpeg")):
        return "科研可视化图谱产物 (Publication Figure)"
    if lower.endswith((".py", ".r", ".sh", ".ipynb")):
        return "可重运行分析代码脚本 (Reproducible Analysis Script)"
    if lower.endswith(".json"):
        return "结构化验证与质控指标 (Structured QC Metrics)"
    return "验证归档研究产物 (Verified Research Artifact)"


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
            raw_path = str(f.get("path") or "")
            fn = html.escape(raw_path)
            raw_sz = f.get("size_str") or _format_file_size(f.get("size_bytes"))
            sz = html.escape(str(raw_sz))
            sh = html.escape(str(f.get("sha256") or ""))
            raw_desc = f.get("description") or _infer_file_description(raw_path)
            desc = html.escape(str(raw_desc))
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
            <p class="academic-paragraph">本科研卷宗包含以下衍生数据分析与验证文件，全部文件均已计算数字哈希防伪清单（详见 <code>CHECKSUMS.sha256</code>）：</p>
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
