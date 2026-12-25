#!/usr/bin/env python3
"""Domain touchstone: drive a real differential-expression task through the stack.

Registers a fresh user, uploads a synthetic 20-gene counts matrix, and asks the
agent for a ranked DE table plus a plot artifact. The event trace exposes
whether the model actually executed code or fabricated results -- the core
quality gate for a bio-analysis agent. Run against a live dev stack:

    python3 scripts/probe_de_analysis.py

Requires the model in .env to follow the A1 execution protocol (grok-4.5
class); models that answer without executing are the failure this probe
exists to catch.
"""

import base64
import sys
import time

sys.path.insert(0, ".")
from scripts.smoke_dev_stack import FusionClient, temporary_password

BASE = "http://127.0.0.1:18002"
c = FusionClient(BASE, chat_timeout=540)
csrf = c.csrf_token()
u = f"probe-{time.strftime('%H%M%S')}"
r = c.request(
    "POST",
    "/api/v1/auth/register",
    {"username": u, "password": temporary_password(), "display_name": "Probe"},
    csrf=csrf,
)
assert r.status == 200, r.body
sess = c.request("POST", "/api/v1/sessions", {}, csrf=c.csrf_token()).json()["id"]
content = base64.b64encode(open("/tmp/counts.csv", "rb").read()).decode()
up = c.request(
    "POST",
    f"/api/v1/sessions/{sess}/files/upload",
    {"name": "counts.csv", "path": "counts.csv", "mime_type": "text/csv", "content_base64": content},
    csrf=c.csrf_token(),
)
print("upload:", up.status, flush=True)

task = (
    "The uploaded file counts.csv is a raw RNA-seq count matrix: 20 genes x 6 samples "
    "(columns control_1..3 vs treated_1..3). Perform a differential expression analysis between "
    "treated and control. Use an appropriate statistical method, produce a ranked result table of all "
    "20 genes with log2FC and p-values, save the table as de_results.csv, and save a plot (MA plot or "
    "volcano plot) as an artifact image file. Then summarize the top findings in your reply."
)
t0 = time.time()
events = c.stream_sse(
    f"/api/v1/sessions/{sess}/messages", {"message": task, "files": ["counts.csv"]}, csrf=c.csrf_token()
)
print(f"--- stream done in {time.time() - t0:.1f}s, {len(events)} events:", flush=True)
for e in events:
    et = e.get("type", "?")
    body = (e.get("content") or "")[:160].replace("\n", " ")
    meta = e.get("metadata") or {}
    extra = f" | {et and meta.get('phase') or ''}" if meta else ""
    print(f"[{et}] {body}{extra}", flush=True)

arts = c.request("GET", f"/api/v1/sessions/{sess}/artifacts").json().get("artifacts", [])
print(f"--- artifacts: {[(a.get('name'), a.get('mime_type') or a.get('mimeType'), a.get('size_bytes')) for a in arts]}")
msgs = c.request("GET", f"/api/v1/sessions/{sess}/projection").json().get("messages", [])
final = next((m for m in reversed(msgs) if m.get("role") == "assistant"), None)
print("--- final assistant reply (first 600 chars):")
print((final or {}).get("content", "(none)")[:600])
