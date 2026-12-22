"""HTML rendering helpers for shared session replay views."""

from __future__ import annotations

import json
from html import escape
from typing import Any


def _render_replay_html(replay: dict[str, Any]) -> str:
    raw_messages = replay.get("messages")
    messages = raw_messages if isinstance(raw_messages, list) else []
    raw_traces = replay.get("traces")
    traces = raw_traces if isinstance(raw_traces, list) else []
    raw_plan = replay.get("plan")
    plan = raw_plan if isinstance(raw_plan, dict) else {}
    raw_plan_steps = plan.get("steps")
    plan_steps = raw_plan_steps if isinstance(raw_plan_steps, list) else []
    raw_files = replay.get("files")
    files = raw_files if isinstance(raw_files, list) else []
    raw_artifacts = replay.get("artifacts")
    artifacts = raw_artifacts if isinstance(raw_artifacts, list) else []
    session_id = escape(str(replay.get("session_id", "")))
    created_at = escape(str(replay.get("created_at", "")))
    return f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>Omics Assistant 组学助手 Replay</title>
    <style>
      :root {{
        --oa-paper: #F7F8F5;
        --oa-card: #FCFDFB;
        --oa-surface: #EFF2EC;
        --oa-ink: #192829;
        --oa-muted: #566B6C;
        --oa-teal: #0E5A4D;
        --oa-teal-soft: #E0EFEA;
        --oa-seal: #B26A10;
        --oa-seal-bg: #FDF4E3;
        --oa-seal-border: #E5C18A;
        --oa-hairline: #CBD4D3;
      }}
      @media (prefers-color-scheme: dark) {{
        :root {{
          --oa-paper: #141A1A;
          --oa-card: #1B2323;
          --oa-surface: #222B2B;
          --oa-ink: #ECEDE9;
          --oa-muted: #A1B0B0;
          --oa-teal: #2DA990;
          --oa-teal-soft: #1B332F;
          --oa-seal: #F3AE3D;
          --oa-seal-bg: #2B2214;
          --oa-seal-border: #6B4D1E;
          --oa-hairline: #2D383A;
        }}
      }}
      * {{ box-sizing: border-box; }}
      body {{
        margin: 0;
        font-family: "Inter", "PingFang SC", "Microsoft YaHei", system-ui, sans-serif;
        font-size: 14px;
        line-height: 1.6;
        color: var(--oa-ink);
        background: var(--oa-paper);
      }}
      main {{ max-width: 1120px; margin: 0 auto; padding: 32px 24px 56px; }}
      .oa-hero {{
        border: 1px solid var(--oa-hairline);
        border-radius: 18px;
        padding: 24px 28px;
        margin-bottom: 20px;
        background: var(--oa-card);
        box-shadow: 0 2px 14px rgba(14, 90, 77, 0.05);
      }}
      .oa-brand-row {{
        display: flex;
        align-items: center;
        justify-content: space-between;
        flex-wrap: wrap;
        gap: 12px;
        margin-bottom: 12px;
      }}
      .oa-brand-lockup {{
        display: inline-flex;
        align-items: center;
        gap: 10px;
      }}
      .oa-seal-pill {{
        display: inline-flex;
        align-items: center;
        gap: 6px;
        border: 1px solid var(--oa-seal-border);
        background: var(--oa-seal-bg);
        color: var(--oa-seal);
        border-radius: 999px;
        padding: 3px 11px;
        font-size: 11.5px;
        font-weight: 600;
        letter-spacing: 0.03em;
      }}
      .oa-panel {{
        border: 1px solid var(--oa-hairline);
        border-radius: 16px;
        padding: 20px 24px;
        margin-bottom: 18px;
        background: var(--oa-card);
      }}
      h1 {{
        margin: 0;
        font-family: "Newsreader", "Noto Serif SC", Georgia, serif;
        font-weight: 600;
        font-size: clamp(26px, 4vw, 38px);
        letter-spacing: -0.015em;
        color: var(--oa-ink);
      }}
      h2 {{
        margin: 0 0 12px;
        color: var(--oa-teal);
        font-size: 0.78rem;
        font-weight: 700;
        letter-spacing: 0.08em;
        text-transform: uppercase;
        padding-bottom: 8px;
        border-bottom: 1px solid var(--oa-hairline);
      }}
      .muted {{ color: var(--oa-muted); }}
      .mono {{ font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12.5px; }}
      .grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 18px; }}
      .item {{
        border: 1px solid var(--oa-hairline);
        border-radius: 12px;
        padding: 13px 16px;
        margin: 10px 0;
        background: var(--oa-surface);
        overflow-wrap: anywhere;
      }}
      .role {{
        display: inline-block;
        font-size: 11px;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 0.06em;
        color: var(--oa-teal);
        background: var(--oa-teal-soft);
        padding: 2px 8px;
        border-radius: 6px;
        margin-bottom: 6px;
      }}
      pre {{
        margin: 6px 0 0;
        font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace;
        font-size: 12px;
        white-space: pre-wrap;
        overflow-wrap: anywhere;
      }}
      ul {{ margin: 8px 0 14px; padding-left: 20px; }}
      li {{ margin: 4px 0; }}
      @media (max-width: 820px) {{ .grid {{ grid-template-columns: 1fr; }} main {{ padding: 16px; }} }}
    </style>
  </head>
  <body>
    <main>
      <section class="oa-hero">
        <div class="oa-brand-row">
          <div class="oa-brand-lockup">
            <svg width="32" height="32" viewBox="0 0 64 64" aria-hidden="true">
              <rect x="3" y="3" width="58" height="58" rx="15" fill="#0E5A4D"/>
              <path d="M19 18C29 18 37 24.5 37 32C37 39.5 29 46 19 46" fill="none" stroke="#F7F8F5" stroke-width="3.6" stroke-linecap="round"/>
              <path d="M45 18C35 18 27 24.5 27 32C27 39.5 35 46 45 46" fill="none" stroke="#BFE5DC" stroke-width="3.2" stroke-linecap="round"/>
              <circle cx="32" cy="32" r="5" fill="#E09B3D" stroke="#F7F8F5" stroke-width="1.8"/>
            </svg>
            <span class="muted">Omics Assistant · 组学助手 · Read-Only Replay</span>
          </div>
          <span class="oa-seal-pill">Sanitized Provenance Snapshot</span>
        </div>
        <h1>Omics Assistant 组学助手 Replay</h1>
        <p class="muted mono" style="margin: 8px 0 0;">Session {session_id} · captured {created_at}</p>
      </section>
      <section class="oa-panel">
        <h2>Messages</h2>
        {_render_replay_messages(messages)}
      </section>
      <section class="oa-panel">
        <h2>Plan / To-Do</h2>
        {_render_replay_plan(plan_steps)}
      </section>
      <section class="grid">
        <div class="oa-panel">
          <h2>Trace stream</h2>
          {_render_replay_traces(traces)}
        </div>
        <div class="oa-panel">
          <h2>Files and artifacts</h2>
          {_render_replay_files("Files", files)}
          {_render_replay_files("Artifacts", artifacts)}
        </div>
      </section>
    </main>
  </body>
</html>"""


def _render_replay_messages(messages: list[Any]) -> str:
    if not messages:
        return '<p class="muted">No messages captured.</p>'
    return "".join(
        f"""<article class="item"><div class="role">{escape(str(message.get("role", "message")))}</div><p style="margin: 4px 0 0; white-space: pre-wrap;">{escape(str(message.get("content", "")))}</p></article>"""
        for message in messages
        if isinstance(message, dict)
    )


def _render_replay_plan(steps: list[Any]) -> str:
    if not steps:
        return '<p class="muted">No plan captured.</p>'
    items = "".join(
        f"""<li><strong>{escape(str(step.get("title", "step")))}</strong> · <span class="mono">{escape(str(step.get("status", "pending")))}</span></li>"""
        for step in steps
        if isinstance(step, dict)
    )
    return f"<ul>{items}</ul>"


def _render_replay_traces(traces: list[Any]) -> str:
    if not traces:
        return '<p class="muted">No trace events captured.</p>'
    return "".join(
        f"""<article class="item"><div class="role">{escape(str(trace.get("type", "trace")))}</div><pre>{escape(json.dumps(trace.get("payload", {}), ensure_ascii=False, indent=2))}</pre></article>"""
        for trace in traces
        if isinstance(trace, dict)
    )


def _render_replay_files(title: str, files: list[Any]) -> str:
    if not files:
        return f'<p class="muted">{escape(title)}: none.</p>'
    items = "".join(
        f"""<li><strong>{escape(str(file.get("name", "file")))}</strong> · <span class="mono muted">{escape(str(file.get("path", "")))}</span></li>"""
        for file in files
        if isinstance(file, dict)
    )
    return f"<h2>{escape(title)}</h2><ul>{items}</ul>"
