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
    return f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>Omics Assistant 组学助手 Replay</title>
    <style>
      body {{ margin: 0; font-family: "Aptos", "Segoe UI", system-ui, sans-serif; color: #2A241F; background: #F8F3EA; }}
      main {{ max-width: 1120px; margin: 0 auto; padding: 28px; }}
      .hero, .panel {{ border: 1px solid rgba(77,59,43,.11); border-radius: 24px; padding: 22px; margin-bottom: 18px; background: rgba(255,250,242,.9); box-shadow: 0 18px 60px rgba(76,55,36,.08); }}
      h1 {{ margin: 0; font-family: Georgia, serif; font-size: clamp(34px, 6vw, 64px); }}
      h2 {{ margin: 0 0 12px; color: #4A3526; font-size: .9rem; letter-spacing: .08em; text-transform: uppercase; }}
      .muted {{ color: #75695F; }}
      .grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 18px; }}
      .item {{ border-radius: 16px; padding: 14px; margin: 10px 0; background: white; overflow-wrap: anywhere; }}
      .role {{ font-weight: 850; color: #9B5B35; }}
      pre {{ white-space: pre-wrap; overflow-wrap: anywhere; }}
      @media (max-width: 800px) {{ .grid {{ grid-template-columns: 1fr; }} main {{ padding: 14px; }} }}
    </style>
  </head>
  <body>
    <main>
      <section class="hero">
        <div class="muted">Omics Assistant · 组学助手 · replay</div>
        <h1>Omics Assistant 组学助手 Replay</h1>
        <p class="muted">Session {escape(str(replay.get("session_id", "")))} · created {escape(str(replay.get("created_at", "")))}</p>
      </section>
      <section class="panel">
        <h2>Messages</h2>
        {_render_replay_messages(messages)}
      </section>
      <section class="panel">
        <h2>Plan / To-Do</h2>
        {_render_replay_plan(plan_steps)}
      </section>
      <section class="grid">
        <div class="panel">
          <h2>Trace stream</h2>
          {_render_replay_traces(traces)}
        </div>
        <div class="panel">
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
        f"""<article class="item"><div class="role">{escape(str(message.get("role", "message")))}</div><p>{escape(str(message.get("content", "")))}</p></article>"""
        for message in messages
        if isinstance(message, dict)
    )


def _render_replay_plan(steps: list[Any]) -> str:
    if not steps:
        return '<p class="muted">No plan captured.</p>'
    items = "".join(
        f"""<li><strong>{escape(str(step.get("title", "step")))}</strong> · {escape(str(step.get("status", "pending")))}</li>"""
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
        f"""<li>{escape(str(file.get("name", "file")))} · {escape(str(file.get("path", "")))}</li>"""
        for file in files
        if isinstance(file, dict)
    )
    return f"<h2>{escape(title)}</h2><ul>{items}</ul>"
