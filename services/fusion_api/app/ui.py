from __future__ import annotations

FUSION_UI_HTML = """<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>Biomni Fusion</title>
    <link rel="stylesheet" href="/ui/fusion.css" />
  </head>
  <body>
    <main id="chat-shell" class="chat-shell">
      <aside class="session-sidebar">
        <div class="sidebar-header">
          <span class="chat-eyebrow">Biomni Fusion · shadow</span>
          <h1 class="sidebar-title">Cancer spatial multi-omics dashboard</h1>
          <p class="sidebar-subtitle">A professional scientific workspace around the real Biomni A1 runtime for cancer spatial multi-omics workflows.</p>
        </div>
        <div class="sidebar-card">
          <h2>Run context</h2>
          <dl>
            <dt>Fusion API</dt><dd>product shell</dd>
            <dt>Runtime</dt><dd>Biomni A1 / Python</dd>
            <dt>Executor boundary</dt><dd>workspace scoped</dd>
          </dl>
        </div>
        <div id="quick-tasks-card" class="sidebar-card quick-tasks-card is-collapsed">
          <div class="panel-title-row">
            <h2>Quick Tasks</h2>
            <button id="toggle-session-list" class="panel-link-button" type="button" hidden>Show more</button>
          </div>
          <ul id="session-list" class="session-list"><li>No sessions yet.</li></ul>
        </div>
        <div class="sidebar-card cloud-files-card">
          <h2>Cloud Files</h2>
          <label class="file-upload-label" for="file-upload-input">Upload input files</label>
          <input id="file-upload-input" class="file-upload-input" type="file" multiple />
          <ul id="file-list" class="file-list"><li>No files uploaded.</li></ul>
        </div>
        <div class="sidebar-card">
          <h2>Results</h2>
          <ul id="artifact-tree" class="artifact-tree artifact-list"><li>No artifacts yet.</li></ul>
        </div>
        <div class="sidebar-card artifact-preview-card">
          <h2>Preview</h2>
          <div id="artifact-preview" class="artifact-preview" aria-live="polite">Select an artifact preview.</div>
        </div>
      </aside>

      <section class="chat-main">
        <header class="chat-header">
          <div>
            <span class="chat-eyebrow">HTTP/SSE · live trace</span>
            <h2 class="chat-title">Plan. Execute. Reproduce.</h2>
            <p class="chat-sub">Monitor retrieval, tool calls, execution logs, artifacts, and failure convergence without leaving the cockpit.</p>
          </div>
          <div class="header-actions">
            <button id="new-session-button" class="secondary-action-button" type="button">New task</button>
            <div class="status-pill" id="connection-status">Ready</div>
            <button id="toggle-right-drawer" class="drawer-toggle" type="button" aria-controls="right-drawer" aria-expanded="true">Trace drawer</button>
          </div>
        </header>

        <section class="chat-board">
          <div id="event-stream" class="event-stream" aria-live="polite"></div>
          <button id="jump-to-latest" class="jump-to-latest" type="button" hidden>Jump to latest</button>
          <form id="fusion-chat-form" data-testid="fusion-chat-form" class="composer">
            <textarea id="message-input" rows="4" placeholder="Ask Biomni to analyze a biomedical task..."></textarea>
            <button id="send-button" type="submit">Send to Biomni</button>
          </form>
        </section>
      </section>

      <aside id="right-drawer" class="right-drawer" aria-label="Operational trace drawer">
        <button id="close-right-drawer" class="drawer-close" type="button">Close trace drawer</button>
        <div class="drawer-card">
          <h2>Trace stream</h2>
          <p>Events appear as a compact data stream: retrieval, tools, execution, artifacts, final answers, and failures.</p>
        </div>
        <div class="drawer-card plan-card">
          <h2>Plan / To-Do</h2>
          <ol id="plan-list" class="plan-list"><li>No plan yet.</li></ol>
        </div>
        <div class="drawer-card runs-card">
          <h2>Runs</h2>
          <ol id="run-list" class="run-list"><li>No runs yet.</li></ol>
        </div>
        <div class="drawer-card replay-card">
          <h2>Replay snapshot</h2>
          <p>Create a stable replay link for the current session messages, traces, files, and artifacts.</p>
          <button id="create-replay-button" type="button">Create replay link</button>
          <div id="replay-link" class="replay-link" aria-live="polite">No replay link yet.</div>
        </div>
        <div class="drawer-card">
          <h2>Safety posture</h2>
          <p>Data lake remains read-only. Workspace and executor output are isolated behind the shadow boundary.</p>
        </div>
      </aside>
      <button id="drawer-backdrop" class="drawer-backdrop" type="button" aria-label="Close trace drawer" hidden></button>
    </main>
    <script src="/ui/fusion.js" defer></script>
  </body>
</html>
"""

FUSION_UI_CSS = """
:root {
  color-scheme: light;
  --bg: #F8FAFC;
  --surface-panel: #FFFFFF;
  --surface-trace: #F1F5F9;
  --surface-strong: #E2E8F0;
  --border-subtle: #E2E8F0;
  --text-primary: #0F172A;
  --text-secondary: #475569;
  --text-tertiary: #94A3B8;
  --accent-brand: #334155;
  --status-success: #166534;
  --status-error: #991B1B;
  --status-warning: #F59E0B;
  --nav-w: 240px;
  --nav-rail-w: 64px;
  --drawer-w: clamp(280px, 22vw, 320px);
  --main-min: 480px;
  --fs-xs: 11px;
  --fs-sm: 13px;
  --fs-base: 14px;
  --fs-lg: 16px;
  --radius-lg: 12px;
  --radius-md: 8px;
  --font-sans: Inter, Geist, "Segoe UI", ui-sans-serif, system-ui, -apple-system, sans-serif;
  --font-mono: "JetBrains Mono", "Fira Code", "Geist Mono", ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
}
* { box-sizing: border-box; }
html, body {
  height: 100%;
  overflow: hidden;
  background: var(--bg);
}
body {
  margin: 0;
  min-height: 100%;
  font-family: var(--font-sans);
  background: var(--bg);
  color: var(--text-primary);
  font-size: var(--fs-base);
  line-height: 1.5;
}
.chat-shell {
  height: 100vh;
  height: 100dvh;
  max-height: 100dvh;
  overflow: hidden;
  display: flex;
  gap: 0;
  background: var(--bg);
}
.session-sidebar { flex: 0 0 var(--nav-w); min-width: 0; min-height: 0; }
.chat-main { flex: 1 1 auto; min-width: 0; min-height: 0; }
.right-drawer { flex: 0 0 var(--drawer-w); min-width: 0; min-height: 0; }
.session-sidebar,
.right-drawer {
  background: var(--surface-panel);
  border-color: var(--border-subtle);
  border-style: solid;
  color: var(--text-secondary);
}
.session-sidebar {
  border-width: 0 1px 0 0;
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 12px;
  overflow: auto;
  max-height: 100dvh;
  overscroll-behavior: contain;
}
.right-drawer {
  border-width: 0 0 0 1px;
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 12px;
  overflow: auto;
  max-height: 100dvh;
  overscroll-behavior: contain;
}
.drawer-backdrop { display: none; }
.sidebar-header { padding: 4px 2px 6px; }
.chat-eyebrow {
  display: inline-flex;
  margin-bottom: 8px;
  color: var(--text-tertiary);
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  letter-spacing: .08em;
  text-transform: uppercase;
}
.sidebar-title,
.chat-title {
  margin: 0;
  color: var(--text-primary);
  font-size: var(--fs-lg);
  font-weight: 500;
  letter-spacing: -0.01em;
  line-height: 1.25;
}
.sidebar-subtitle,
.chat-sub,
.drawer-card p {
  color: var(--text-secondary);
  margin: 6px 0 0;
  font-size: var(--fs-sm);
}
.sidebar-card,
.drawer-card {
  border: 0;
  border-bottom: 1px solid var(--border-subtle);
  border-radius: 0;
  background: transparent;
  padding: 10px 2px 12px;
}
.sidebar-card h2,
.drawer-card h2 {
  margin: 0 0 10px;
  color: var(--text-primary);
  font-size: var(--fs-sm);
  font-weight: 500;
  letter-spacing: .02em;
}
dl { margin: 0; }
dt { color: var(--text-tertiary); font-family: var(--font-mono); font-size: var(--fs-xs); }
dd { margin: 0 0 8px; color: var(--text-primary); font-size: var(--fs-sm); font-weight: 500; }
.panel-title-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
}
.panel-title-row h2 { margin: 0; }
.panel-link-button {
  justify-self: auto;
  border: 0;
  padding: 2px 0;
  background: transparent;
  color: var(--accent-brand);
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
}
.panel-link-button:hover { filter: none; text-decoration: underline; }
.quick-tasks-card.is-collapsed .session-list {
  max-height: 260px;
  overflow: hidden;
}
.chat-main {
  height: 100dvh;
  overflow: hidden;
  display: grid;
  grid-template-rows: auto minmax(0, 1fr);
  background: var(--bg);
}
.chat-header {
  min-height: 72px;
  border-bottom: 1px solid var(--border-subtle);
  padding: 14px 16px;
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 16px;
}
.header-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  justify-content: flex-end;
}
.status-pill {
  white-space: nowrap;
  padding: 5px 9px;
  border-radius: 999px;
  background: rgba(51, 65, 85, .08);
  color: var(--accent-brand);
  border: 1px solid rgba(51, 65, 85, .22);
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  font-weight: 500;
}
.secondary-action-button {
  justify-self: auto;
  white-space: nowrap;
  background: var(--surface-strong);
  border-color: var(--border-subtle);
  color: var(--text-primary);
  font-size: var(--fs-xs);
}
.secondary-action-button:hover {
  border-color: rgba(51, 65, 85, .42);
  background: rgba(51, 65, 85, .10);
}
.drawer-toggle {
  display: none;
  justify-self: auto;
  white-space: nowrap;
  background: var(--surface-strong);
  border-color: var(--border-subtle);
  color: var(--text-primary);
  font-size: var(--fs-xs);
}
.drawer-close {
  display: none;
  justify-self: stretch;
  background: var(--surface-strong);
  border-color: var(--border-subtle);
  color: var(--text-primary);
  font-size: var(--fs-xs);
}
.chat-board {
  min-height: 0;
  overflow: hidden;
  display: grid;
  grid-template-rows: minmax(0, 1fr) auto;
}
.event-stream {
  min-height: 0;
  overflow: auto;
  overscroll-behavior: contain;
  scroll-behavior: smooth;
  padding: 12px 16px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.event-card {
  position: relative;
  width: 100%;
  align-self: stretch;
  border: 0;
  border-radius: 0;
  padding: 8px 12px 8px 14px;
  background: transparent;
  color: var(--text-primary);
  overflow: visible;
}
.event-card::before {
  content: "";
  position: absolute;
  inset: 0 auto 0 0;
  width: 2px;
  background: var(--text-tertiary);
}
.event-card.user_message,
.event-card.final_answer {
  align-self: stretch;
  max-width: 100%;
  background: transparent;
  border: 0;
}
.event-card.user_message::before,
.event-card.assistant_delta::before,
.event-card.final_answer::before {
  background: var(--accent-brand);
}
.event-card.retrieval_started::before,
.event-card.retrieval_completed::before {
  background: #38BDF8;
}
.event-card.tool_call_started::before,
.event-card.tool_result::before,
.event-card.execution_started::before,
.event-card.execution_completed::before {
  background: var(--status-warning);
}
.event-card.artifact_created::before,
.event-card.execution_completed::before,
.event-card.final_answer::before {
  background: var(--status-success);
}
.event-card.error,
.event-card.failure_converged {
  border-color: rgba(153, 27, 27, .35);
}
.event-card.error::before,
.event-card.failure_converged::before {
  background: var(--status-error);
}
.event-card.is-focused {
  outline: 1px solid var(--accent-brand);
  outline-offset: -1px;
  background: rgba(51, 65, 85, .08);
}
.event-title {
  margin: 0 0 6px;
  color: var(--text-primary);
  font-size: var(--fs-sm);
  font-weight: 500;
}
.event-content {
  white-space: pre-wrap;
  color: var(--text-primary);
  font-size: var(--fs-base);
}
.event-meta {
  margin: 8px 0 0;
  color: var(--text-secondary);
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  overflow-wrap: anywhere;
  background: var(--surface-trace);
  border: 1px solid var(--border-subtle);
  border-radius: 6px;
  padding: 8px;
}
.trace-details {
  color: var(--text-secondary);
  border-left: 2px solid var(--accent-brand);
  padding-left: 8px;
}
.trace-summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  color: var(--text-primary);
  cursor: pointer;
  font-size: var(--fs-sm);
  font-weight: 500;
}
.trace-summary::-webkit-details-marker { color: var(--text-tertiary); }
.trace-summary-kind { color: var(--text-tertiary); font-family: var(--font-mono); font-size: var(--fs-xs); text-transform: uppercase; }
.trace-details[open] .trace-summary { margin-bottom: 8px; }
.trace-inline-content { white-space: pre-wrap; color: var(--text-secondary); font-size: var(--fs-sm); }
.jump-to-latest {
  position: sticky;
  bottom: 12px;
  justify-self: center;
  z-index: 2;
  margin: -46px auto 8px;
  background: var(--surface-strong);
  border-color: var(--border-subtle);
}
.jump-to-latest[hidden] { display: none; }
.artifact-list,
.artifact-tree,
.file-list,
.session-list,
.plan-list,
.run-list {
  list-style: none;
  padding: 0;
  margin: 0;
  display: grid;
  gap: 4px;
}
.file-list { margin-top: 8px; }
.artifact-list li,
.artifact-tree li,
.file-list li,
.session-list li {
  padding: 7px 8px;
  border-radius: 6px;
  color: var(--text-secondary);
  overflow-wrap: anywhere;
  font-size: var(--fs-sm);
}
.session-list li.session-node {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 6px;
  align-items: start;
}
.artifact-list li:hover,
.artifact-tree li:hover,
.file-list li:hover,
.session-list li:hover { background: var(--border-subtle); }
.session-list button {
  width: 100%;
  justify-self: stretch;
  border-radius: 6px;
  padding: 7px 8px;
  color: var(--text-secondary);
  background: transparent;
  text-align: left;
  border: 1px solid transparent;
}
.session-list .session-delete-button {
  width: auto;
  justify-self: end;
  padding: 7px 8px;
  text-align: center;
}
.session-list button:hover,
.session-list button.active {
  border-color: var(--border-subtle);
  background: var(--surface-trace);
  color: var(--text-primary);
}
.session-list button.active { border-left-color: var(--accent-brand); }
.session-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 6px;
  align-items: stretch;
}
.session-list .session-delete-button,
.plan-archive-button {
  justify-self: center;
  align-self: start;
  border-color: rgba(239, 68, 68, .35);
  background: rgba(239, 68, 68, .12);
  color: var(--text-primary);
}
.session-list .session-delete-button {
  width: auto;
  min-width: 34px;
  padding: 7px 9px;
}
.plan-archive-button {
  padding: 4px 8px;
  font-size: var(--fs-xs);
}
.session-node-name,
.file-node-name,
.artifact-node-name,
.run-node-name {
  display: block;
  color: var(--text-primary);
  font-size: var(--fs-sm);
  font-weight: 500;
}
.session-node-id,
.session-node-meta,
.file-node-meta,
.artifact-node-meta,
.run-node-meta {
  display: block;
  margin-top: 2px;
  color: var(--text-tertiary);
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
}
.file-upload-label {
  display: inline-flex;
  width: fit-content;
  margin-bottom: 8px;
  border-radius: 6px;
  padding: 6px 8px;
  background: rgba(51, 65, 85, .08);
  color: var(--accent-brand);
  border: 1px solid rgba(51, 65, 85, .22);
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
}
.file-upload-input {
  width: 100%;
  color: var(--text-secondary);
  font-size: 12px;
}
.artifact-tree ul {
  list-style: none;
  margin: 4px 0 0 12px;
  padding: 0;
  display: grid;
  gap: 4px;
}
.artifact-node-icon {
  display: inline-block;
  width: 13px;
  height: 13px;
  margin-right: 5px;
  color: var(--text-tertiary);
  vertical-align: -2px;
}
.artifact-node-preview {
  display: inline-flex;
  width: fit-content;
  margin-top: 4px;
  border-radius: 4px;
  padding: 1px 6px;
  background: rgba(51, 65, 85, .08);
  color: var(--accent-brand);
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  text-transform: uppercase;
}
.artifact-node-actions {
  margin-top: 6px;
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.artifact-preview-button { justify-self: start; padding: 5px 8px; font-size: 12px; }
.artifact-preview {
  min-height: 70px;
  padding: 8px;
  border-radius: 6px;
  background: var(--surface-trace);
  color: var(--text-secondary);
  overflow: auto;
  font-size: var(--fs-sm);
}
.artifact-preview h3 {
  margin: 0 0 8px;
  color: var(--text-primary);
  font-size: var(--fs-base);
  font-weight: 500;
}
.artifact-preview-image {
  display: block;
  max-width: 100%;
  border-radius: 6px;
  border: 1px solid var(--border-subtle);
  background: var(--surface-trace);
}
.artifact-preview-table {
  width: 100%;
  border-collapse: collapse;
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  background: var(--surface-panel);
  overflow: hidden;
}
.artifact-preview-table th,
.artifact-preview-table td {
  border: 1px solid var(--border-subtle);
  padding: 5px 6px;
  text-align: left;
  vertical-align: top;
}
.artifact-preview-text {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  margin: 0;
  padding: 8px;
  border-radius: 6px;
  background: var(--surface-trace);
  color: var(--text-primary);
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
}
.plan-list li,
.run-list li {
  display: grid;
  grid-template-columns: 14px minmax(0, 1fr);
  column-gap: 8px;
  row-gap: 3px;
  align-items: start;
  padding: 7px 8px;
  border-radius: 6px;
  color: var(--text-secondary);
  font-size: var(--fs-sm);
}
.plan-list li:hover,
.run-list li:hover { background: var(--border-subtle); }
.plan-step-check {
  width: 14px;
  height: 14px;
  margin-top: 2px;
  border-radius: 4px;
  border: 1px solid var(--text-tertiary);
  display: inline-grid;
  place-items: center;
  color: transparent;
  font-size: 10px;
  line-height: 1;
}
.plan-step-check.running {
  border-color: var(--accent-brand);
  color: transparent;
  animation: plan-spin 900ms linear infinite;
}
.plan-step-check.running::after {
  content: "";
  width: 7px;
  height: 7px;
  border-radius: 999px;
  border: 1px solid var(--accent-brand);
  border-top-color: transparent;
}
.plan-step-check.completed {
  border-color: var(--status-success);
  background: var(--status-success);
  color: #04130D;
}
.plan-step-check.failed {
  border-color: var(--status-error);
  background: rgba(153, 27, 27, .08);
  color: var(--status-error);
}
.plan-step-title {
  min-width: 0;
  color: var(--text-primary);
  font-size: var(--fs-sm);
  font-weight: 500;
}
.plan-step-title.running { color: var(--accent-brand); }
.plan-step-title.completed { color: var(--text-secondary); text-decoration: line-through; }
.plan-step-title.failed { color: var(--status-error); }
.plan-step-status {
  grid-column: 2;
  width: fit-content;
  border-radius: 4px;
  padding: 1px 6px;
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  text-transform: uppercase;
  background: rgba(148, 163, 184, .14);
  color: var(--text-tertiary);
}
.plan-step-status.completed { color: var(--status-success); background: rgba(22, 101, 52, .08); }
.plan-step-status.running { color: var(--accent-brand); background: rgba(51, 65, 85, .08); }
.plan-step-status.failed { color: var(--status-error); background: rgba(153, 27, 27, .08); }
.run-cancel-button,
.plan-step-archive-button {
  grid-column: 2;
  justify-self: start;
}
.destructive-action-button {
  border: 1px solid rgba(153, 27, 27, .25);
  border-radius: 6px;
  background: rgba(153, 27, 27, .06);
  color: var(--status-error);
  font-size: var(--fs-xs);
}
.destructive-action-button:hover {
  border-color: var(--status-error);
  background: rgba(153, 27, 27, .08);
  color: var(--text-primary);
}
.replay-card { display: grid; gap: 8px; }
.replay-card button { justify-self: start; }
.replay-link {
  min-height: 38px;
  padding: 8px;
  border-radius: 6px;
  color: var(--text-secondary);
  background: var(--surface-trace);
  overflow-wrap: anywhere;
  font-size: var(--fs-sm);
}
.replay-link a,
.artifact-node-link { color: var(--accent-brand); text-decoration: none; }
.replay-link a:hover,
.artifact-node-link:hover { text-decoration: underline; }
.composer {
  position: sticky;
  bottom: 0;
  z-index: 3;
  border-top: 1px solid var(--border-subtle);
  padding: 10px 12px;
  display: block;
  background: var(--surface-panel);
}
textarea {
  width: 100%;
  resize: vertical;
  min-height: 84px;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  padding: 10px 112px 10px 12px;
  padding-right: 112px;
  background: var(--surface-panel);
  color: var(--text-primary);
  font: inherit;
  font-size: var(--fs-base);
}
.composer button[type="submit"] {
  position: absolute;
  right: 22px;
  bottom: 22px;
  padding: 7px 10px;
  background: var(--accent-brand);
}
textarea::placeholder { color: var(--text-tertiary); }
textarea:focus,
button:focus-visible,
a:focus-visible,
.file-upload-label:focus-visible {
  outline: 2px solid var(--accent-brand);
  outline-offset: 2px;
}
button {
  justify-self: end;
  border: 1px solid rgba(51, 65, 85, .25);
  border-radius: 6px;
  padding: 8px 12px;
  color: var(--text-primary);
  background: var(--accent-brand);
  font-size: var(--fs-sm);
  font-weight: 500;
  cursor: pointer;
}
button:hover { filter: brightness(1.08); }
button:disabled { cursor: wait; opacity: .58; }
@keyframes plan-spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) {
  .event-stream { scroll-behavior: auto; }
  .plan-step-check.running { animation: none; }
  .right-drawer { transition: none; }
}
@media (max-width: 1024px) {
  .chat-shell {
    --nav-w: 64px;
  }
  .session-sidebar {
    padding: 8px 6px;
    gap: 8px;
    align-items: stretch;
    overflow: auto;
    overscroll-behavior: contain;
  }
  .sidebar-header,
  .sidebar-card {
    padding: 8px 6px;
  }
  .sidebar-title,
  .sidebar-subtitle,
  .sidebar-card dl,
  .session-node-meta,
  .file-node-meta,
  .artifact-node-meta,
  .artifact-preview-card,
  .cloud-files-card .file-list,
  .sidebar-card .artifact-tree,
  .file-upload-input {
    display: none;
  }
  .chat-eyebrow,
  .sidebar-card h2,
  .panel-title-row h2,
  .file-upload-label,
  .panel-link-button {
    font-size: 10px;
    line-height: 1.2;
    writing-mode: vertical-rl;
    text-orientation: mixed;
  }
  .panel-title-row {
    justify-content: center;
    margin-bottom: 6px;
  }
  .session-list button {
    min-height: 36px;
    padding: 6px 4px;
    text-align: center;
  }
  .session-row {
    grid-template-columns: minmax(0, 1fr);
  }
  .session-list .session-delete-button {
    width: 100%;
    min-width: 0;
    padding: 6px 4px;
  }
  .session-node-name,
  .file-node-name,
  .artifact-node-name,
.run-node-name {
    font-size: 10px;
    line-height: 1.1;
  }
  .drawer-toggle { display: inline-flex; }
  .drawer-close {
    display: inline-flex;
    position: sticky;
    top: 0;
    z-index: 1;
    justify-content: center;
  }
  .right-drawer {
    position: fixed;
    z-index: 20;
    top: 0;
    right: 0;
    bottom: 0;
    width: min(var(--drawer-w), calc(100vw - var(--nav-rail-w)));
    border-width: 0 0 0 1px;
    transform: translateX(100%);
    opacity: 0;
    pointer-events: none;
    transition: transform 160ms ease, opacity 160ms ease;
  }
  .chat-shell.drawer-open .right-drawer {
    transform: translateX(0);
    opacity: 1;
    pointer-events: auto;
  }
  .drawer-backdrop {
    position: fixed;
    inset: 0;
    z-index: 19;
    border: 0;
    padding: 0;
    background: rgba(0, 0, 0, .42);
  }
  .chat-shell.drawer-open .drawer-backdrop { display: block; }
  .chat-shell:not(.drawer-open) .drawer-backdrop { display: none; }
}
@media (max-width: 767px) {
  .chat-shell {
    flex-direction: column;
  }
  .chat-main { order: 1; height: auto; min-height: 0; flex: 1 1 auto; }
  .chat-header { flex-direction: column; padding: 12px; }
  .header-actions { width: 100%; justify-content: space-between; }
  .session-sidebar {
    order: 2;
    flex: 0 0 34dvh;
    border-width: 1px 0 0;
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    align-items: stretch;
  }
  .sidebar-header,
  .sidebar-card { min-width: 0; }
  .sidebar-title,
  .sidebar-subtitle,
  .sidebar-card dl,
  .session-node-meta,
  .file-node-meta,
  .artifact-node-meta,
  .cloud-files-card .file-list,
  .sidebar-card .artifact-tree,
  .file-upload-input {
    display: block;
  }
  .artifact-preview-card { display: block; }
  .chat-eyebrow,
  .sidebar-card h2,
  .panel-title-row h2,
  .file-upload-label,
  .panel-link-button {
    writing-mode: horizontal-tb;
    font-size: var(--fs-xs);
  }
  .sidebar-title { display: block; font-size: var(--fs-sm); }
  .sidebar-subtitle { display: block; font-size: var(--fs-xs); }
  .right-drawer {
    top: auto;
    left: 0;
    width: 100vw;
    max-height: min(76vh, 620px);
    border-width: 1px 0 0;
    transform: translateY(100%);
  }
  .chat-shell.drawer-open .right-drawer { transform: translateY(0); }
  .event-card,
  textarea { width: 100%; }
  .event-card.user_message { max-width: 100%; }
}
"""

FUSION_UI_JS = r"""
const state = {
  sessionId: null,
  assistantBuffer: "",
  liveAssistantCard: null,
  liveAssistantContent: "",
  liveAssistantMetadata: {},
  sessions: [],
  files: [],
  artifacts: [],
  artifactTree: [],
  planSteps: [],
  runs: [],
  sessionsExpanded: false,
  rightDrawerOpen: true
};

const shell = document.getElementById("chat-shell");
const form = document.querySelector('[data-testid="fusion-chat-form"]');
const input = document.getElementById("message-input");
const stream = document.getElementById("event-stream");
const statusPill = document.getElementById("connection-status");
const sessionList = document.getElementById("session-list");
const quickTasksCard = document.getElementById("quick-tasks-card");
const toggleSessionListButton = document.getElementById("toggle-session-list");
const fileUploadInput = document.getElementById("file-upload-input");
const fileList = document.getElementById("file-list");
const artifactTree = document.getElementById("artifact-tree");
const artifactPreview = document.getElementById("artifact-preview");
const planList = document.getElementById("plan-list");
const runList = document.getElementById("run-list");
const sendButton = document.getElementById("send-button");
const newSessionButton = document.getElementById("new-session-button");
const replayButton = document.getElementById("create-replay-button");
const replayLink = document.getElementById("replay-link");
const jumpToLatestButton = document.getElementById("jump-to-latest");
const toggleRightDrawerButton = document.getElementById("toggle-right-drawer");
const closeRightDrawerButton = document.getElementById("close-right-drawer");
const drawerBackdrop = document.getElementById("drawer-backdrop");

const MAX_COLLAPSED_SESSIONS = 8;
const ACTIVE_SESSION_STORAGE_KEY = "biomni.fusion.activeSessionId";

const labels = {
  assistant_delta: "Assistant",
  plan_created: "Plan created",
  plan_step_started: "Plan step started",
  plan_step_completed: "Plan step completed",
  plan_step_failed: "Plan step failed",
  run_cancelled: "Run cancelled",
  retrieval_started: "Retrieval started",
  retrieval_completed: "Retrieval completed",
  tool_call_started: "Tool call",
  tool_result: "Tool result",
  execution_started: "Execution started",
  execution_completed: "Execution completed",
  artifact_created: "Artifact",
  final_answer: "Final answer",
  error: "Error",
  failure_converged: "Failure converged",
  done: "Done"
};

function setStatus(text) {
  statusPill.textContent = text;
}

function rememberActiveSession(sessionId) {
  try {
    if (sessionId) localStorage.setItem(ACTIVE_SESSION_STORAGE_KEY, sessionId);
    else localStorage.removeItem(ACTIVE_SESSION_STORAGE_KEY);
  } catch {
    // Local storage can be disabled in hardened browsers; session restore is best-effort.
  }
}

function recalledActiveSessionId() {
  try {
    return localStorage.getItem(ACTIVE_SESSION_STORAGE_KEY);
  } catch {
    return null;
  }
}

function isCompactLayout() {
  return window.matchMedia("(max-width: 1024px)").matches;
}

function setRightDrawerOpen(open, { userInitiated = false } = {}) {
  state.rightDrawerOpen = open;
  shell.classList.toggle("drawer-open", open);
  toggleRightDrawerButton.setAttribute("aria-expanded", String(open));
  toggleRightDrawerButton.textContent = open ? "Hide trace drawer" : "Trace drawer";
  drawerBackdrop.hidden = !open || !isCompactLayout();
  if (userInitiated) shell.dataset.drawerUserChoice = "true";
}

function toggleRightDrawer() {
  setRightDrawerOpen(!state.rightDrawerOpen, { userInitiated: true });
}

function applyResponsiveDrawerMode() {
  if (!isCompactLayout()) {
    delete shell.dataset.drawerUserChoice;
    setRightDrawerOpen(true);
    drawerBackdrop.hidden = true;
    return;
  }
  if (shell.dataset.drawerUserChoice !== "true") {
    setRightDrawerOpen(false);
    return;
  }
  setRightDrawerOpen(state.rightDrawerOpen);
}

function escapeText(value) {
  return String(value ?? "").replace(/[&<>"]/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[char]));
}

function metadataSummary(metadata) {
  if (!metadata || Object.keys(metadata).length === 0) return "";
  return JSON.stringify(metadata, null, 2);
}

function isDetailedTraceEvent(type) {
  return [
    "trace",
    "retrieval_started",
    "retrieval_completed",
    "artifact_created",
    "done"
  ].includes(type);
}

function isStreamAtBottom() {
  return stream.scrollHeight - stream.scrollTop - stream.clientHeight < 56;
}

function toggleJumpToLatest() {
  jumpToLatestButton.hidden = isStreamAtBottom();
}

function scrollToLatest({ smooth = false } = {}) {
  requestAnimationFrame(() => {
    stream.scrollTo({ top: stream.scrollHeight, behavior: smooth ? "smooth" : "auto" });
    toggleJumpToLatest();
  });
}

function eventCardBody(type, content, metadata) {
  const summary = metadataSummary(metadata);
  if (isDetailedTraceEvent(type)) {
    return `
      <details class="trace-details">
        <summary class="trace-summary"><span>${escapeText(labels[type] ?? type)}</span><span class="trace-summary-kind">details</span></summary>
        <div class="trace-inline-content">${escapeText(content ?? "")}</div>
        ${summary ? `<pre class="event-meta">${escapeText(summary)}</pre>` : ""}
      </details>
    `;
  }
  return `
    <p class="event-title">${escapeText(labels[type] ?? type)}</p>
    <div class="event-content">${escapeText(content ?? "")}</div>
    ${summary ? `<pre class="event-meta">${escapeText(summary)}</pre>` : ""}
  `;
}

function addCard(type, content, metadata = {}, { forceScroll = false } = {}) {
  const shouldStick = forceScroll || isStreamAtBottom();
  const card = document.createElement("article");
  card.className = `event-card ${type}`;
  const stepId = metadata?.step_id ?? metadata?.task_id ?? null;
  if (stepId) card.dataset.stepId = String(stepId);
  card.innerHTML = eventCardBody(type, content, metadata);
  stream.appendChild(card);
  if (shouldStick) scrollToLatest();
  else toggleJumpToLatest();
}

function upsertAssistantDeltaCard(content, metadata = {}) {
  const shouldStick = isStreamAtBottom();
  state.liveAssistantContent += content ?? "";
  state.liveAssistantMetadata = metadata ?? {};
  let card = state.liveAssistantCard;
  if (!card || !stream.contains(card)) {
    card = document.createElement("article");
    card.className = "event-card assistant_delta is-streaming";
    stream.appendChild(card);
    state.liveAssistantCard = card;
  }
  card.innerHTML = eventCardBody("assistant_delta", state.liveAssistantContent, state.liveAssistantMetadata);
  if (shouldStick) scrollToLatest();
  else toggleJumpToLatest();
}

function finishLiveAssistantCard() {
  if (state.liveAssistantCard) {
    state.liveAssistantCard.classList.remove("is-streaming");
  }
  state.liveAssistantCard = null;
  state.liveAssistantContent = "";
  state.liveAssistantMetadata = {};
}

function renderSessions() {
  sessionList.innerHTML = "";
  if (state.sessions.length === 0) {
    const empty = document.createElement("li");
    empty.textContent = "No sessions yet.";
    sessionList.appendChild(empty);
    return;
  }
  const visibleSessions = state.sessionsExpanded ? state.sessions : state.sessions.slice(0, MAX_COLLAPSED_SESSIONS);
  quickTasksCard.classList.toggle("is-collapsed", !state.sessionsExpanded);
  toggleSessionListButton.hidden = state.sessions.length <= MAX_COLLAPSED_SESSIONS;
  toggleSessionListButton.textContent = state.sessionsExpanded
    ? "Show fewer"
    : `Show more (${state.sessions.length - MAX_COLLAPSED_SESSIONS})`;
  for (const session of visibleSessions) {
    const item = document.createElement("li");
    item.className = "session-node";
    const button = document.createElement("button");
    button.type = "button";
    button.className = `session-select-button ${session.id === state.sessionId ? "active" : ""}`;
    button.innerHTML = `
      <span class="session-node-name">${escapeText(session.title ?? session.id)}</span>
      <span class="session-node-id">${escapeText(session.id)}</span>
      <span class="session-node-meta">${escapeText(session.message_count)} messages · ${escapeText(session.file_count)} files · ${escapeText(session.artifact_count)} artifacts</span>
    `;
    button.addEventListener("click", () => switchSession(session.id));
    const deleteButton = document.createElement("button");
    deleteButton.type = "button";
    deleteButton.className = "session-delete-button destructive-action-button";
    deleteButton.setAttribute("aria-label", `Delete session ${session.id}`);
    deleteButton.textContent = "Delete";
    deleteButton.addEventListener("click", (event) => {
      event.stopPropagation();
      deleteSession(session.id);
    });
    item.appendChild(button);
    item.appendChild(deleteButton);
    sessionList.appendChild(item);
  }
}

toggleSessionListButton.addEventListener("click", () => {
  state.sessionsExpanded = !state.sessionsExpanded;
  renderSessions();
});

newSessionButton.addEventListener("click", startNewSession);

async function loadSessions() {
  const response = await fetch("/chat/sessions");
  if (!response.ok) throw new Error(`Session list failed: ${response.status}`);
  const payload = await response.json();
  state.sessions = Array.isArray(payload.sessions) ? payload.sessions : [];
  renderSessions();
  return state.sessions;
}

async function restoreInitialSession() {
  const sessions = await loadSessions();
  if (sessions.length === 0) return;
  const recalled = recalledActiveSessionId();
  const target = sessions.find((session) => session.id === recalled)?.id ?? sessions[0]?.id;
  if (target) await switchSession(target);
}


function resetActiveProjection() {
  state.sessionId = null;
  rememberActiveSession(null);
  state.files = [];
  state.artifacts = [];
  state.artifactTree = [];
  state.planSteps = [];
  state.runs = [];
  state.assistantBuffer = "";
  state.liveAssistantCard = null;
  state.liveAssistantContent = "";
  state.liveAssistantMetadata = {};
  stream.innerHTML = "";
  artifactPreview.textContent = "Select an artifact preview.";
  replayLink.textContent = "No replay link yet.";
  renderFiles();
  renderArtifactTree();
  renderPlan();
  renderRuns();
  renderSessions();
}

function startNewSession() {
  resetActiveProjection();
  setStatus("Ready");
  addCard("trace", "New task ready. Send a message to create an isolated Fusion session.", { transient: true }, { forceScroll: true });
  input.focus();
}

async function deleteSession(sessionId) {
  if (!sessionId) return;
  if (!window.confirm(`Delete session ${sessionId}? Workspace files will remain on disk.`)) return;
  const previousSessions = [...state.sessions];
  const previousActiveSessionId = state.sessionId;
  const previousFiles = [...state.files];
  const previousArtifacts = [...state.artifacts];
  const previousPlanSteps = [...state.planSteps];
  const previousArtifactTree = [...state.artifactTree];
  const previousStreamHtml = stream.innerHTML;
  state.sessions = state.sessions.filter((session) => session.id !== sessionId);
  if (state.sessionId === sessionId) {
    state.sessionId = null;
    rememberActiveSession(null);
    state.files = [];
    state.artifacts = [];
    state.artifactTree = [];
    state.planSteps = [];
    stream.innerHTML = "";
    renderFiles();
    renderArtifactTree();
    renderPlan();
  }
  renderSessions();
  setStatus("Deleting session");
  try {
    const response = await fetch(`/chat/sessions/${encodeURIComponent(sessionId)}`, { method: "DELETE" });
    if (!response.ok) throw new Error(`Session delete failed: ${response.status}`);
    setStatus("Ready");
    addCard("trace", "Session deleted.", { session_id: sessionId });
  } catch (error) {
    state.sessions = previousSessions;
    state.sessionId = previousActiveSessionId;
    state.files = previousFiles;
    state.artifacts = previousArtifacts;
    state.planSteps = previousPlanSteps;
    state.artifactTree = previousArtifactTree;
    stream.innerHTML = previousStreamHtml;
    renderSessions();
    renderFiles();
    renderArtifactTree();
    renderPlan();
    setStatus("Delete needs attention");
    addCard("error", error instanceof Error ? error.message : String(error), {});
  }
}

async function switchSession(sessionId) {
  const response = await fetch(`/chat/sessions/${encodeURIComponent(sessionId)}`);
  if (!response.ok) throw new Error(`Session load failed: ${response.status}`);
  const session = await response.json();
  state.sessionId = session.id;
  rememberActiveSession(session.id);
  const history = await loadSessionHistory(session.id);
  await loadSessionDetails(session.id);
  renderSessionHistory(history);
  renderFiles();
  renderArtifactTree();
  renderPlan();
  renderRuns();
  renderSessions();
  setStatus("Ready");
}

async function loadSessionHistory(sessionId) {
  const [sessionResponse, tracesResponse] = await Promise.all([
    fetch(`/chat/sessions/${encodeURIComponent(sessionId)}`),
    fetch(`/chat/sessions/${encodeURIComponent(sessionId)}/traces`)
  ]);
  if (!sessionResponse.ok) throw new Error(`Session history load failed: ${sessionResponse.status}`);
  if (!tracesResponse.ok) throw new Error(`Session traces load failed: ${tracesResponse.status}`);
  const sessionPayload = await sessionResponse.json();
  const tracesPayload = await tracesResponse.json();
  return {
    messages: Array.isArray(sessionPayload.messages) ? sessionPayload.messages : [],
    traces: Array.isArray(tracesPayload.traces) ? tracesPayload.traces : []
  };
}

function isInternalHistoricalTrace(trace) {
  const metadata = trace?.payload?.metadata;
  return trace?.type === "trace" && metadata && metadata.phase === "runtime_started";
}

function renderSessionHistory(history) {
  stream.innerHTML = "";
  state.liveAssistantCard = null;
  state.liveAssistantContent = "";
  state.liveAssistantMetadata = {};
  state.assistantBuffer = "";
  const messages = history.messages ?? [];
  const traces = history.traces ?? [];
  if (messages.length === 0 && traces.length === 0) {
    addCard("trace", "Session loaded. No conversation has been captured yet.", { session_id: state.sessionId, historical: true });
  }
  for (const message of messages) {
    const type = message.role === "user" ? "user_message" : "final_answer";
    addCard(type, message.content, { created_at: message.created_at, historical: true });
  }
  for (const trace of traces) {
    if (!trace || trace.type === "final_answer" || isInternalHistoricalTrace(trace)) continue;
    const payload = trace.payload ?? {};
    addCard(trace.type, payload.content, { ...(payload.metadata ?? {}), created_at: trace.created_at, historical: true });
  }
  scrollToLatest();
}

async function loadSessionDetails(sessionId) {
  const [filesResponse, artifactsResponse, planResponse, runsResponse] = await Promise.all([
    fetch(`/chat/sessions/${encodeURIComponent(sessionId)}/files`),
    fetch(`/chat/sessions/${encodeURIComponent(sessionId)}/artifacts`),
    fetch(`/chat/sessions/${encodeURIComponent(sessionId)}/plan`),
    fetch(`/chat/sessions/${encodeURIComponent(sessionId)}/runs`)
  ]);
  if (!filesResponse.ok) throw new Error(`Session files load failed: ${filesResponse.status}`);
  if (!artifactsResponse.ok) throw new Error(`Session artifacts load failed: ${artifactsResponse.status}`);
  if (!planResponse.ok) throw new Error(`Session plan load failed: ${planResponse.status}`);
  if (!runsResponse.ok) throw new Error(`Session runs load failed: ${runsResponse.status}`);
  const filesPayload = await filesResponse.json();
  const artifactsPayload = await artifactsResponse.json();
  const planPayload = await planResponse.json();
  const runsPayload = await runsResponse.json();
  state.files = Array.isArray(filesPayload.files) ? filesPayload.files : [];
  state.artifacts = Array.isArray(artifactsPayload.artifacts) ? artifactsPayload.artifacts : [];
  state.artifactTree = [];
  state.planSteps = Array.isArray(planPayload.steps) ? planPayload.steps : [];
  state.runs = Array.isArray(runsPayload.runs) ? runsPayload.runs : [];
}

async function loadRuns() {
  if (!state.sessionId) {
    state.runs = [];
    renderRuns();
    return;
  }
  const response = await fetch(`/chat/sessions/${encodeURIComponent(state.sessionId)}/runs`);
  if (!response.ok) throw new Error(`Runs load failed: ${response.status}`);
  const payload = await response.json();
  state.runs = Array.isArray(payload.runs) ? payload.runs : [];
  renderRuns();
}

function renderRuns() {
  runList.innerHTML = "";
  if (state.runs.length === 0) {
    const empty = document.createElement("li");
    empty.textContent = "No runs yet.";
    runList.appendChild(empty);
    return;
  }
  for (const run of state.runs.slice().reverse()) {
    const item = document.createElement("li");
    const status = run.status ?? "unknown";
    const runId = run.id ?? "";
    item.innerHTML = `
      <span class="run-node-name">${escapeText(runId)}</span>
      <span class="run-node-meta">${escapeText(status)} · ${escapeText(run.started_at ?? "")}</span>
      ${status === "running" ? `<button class="run-cancel-button destructive-action-button" type="button" aria-label="Cancel run ${escapeText(runId)}">Cancel</button>` : ""}
    `;
    const cancelButton = item.querySelector(".run-cancel-button");
    if (cancelButton) cancelButton.addEventListener("click", () => cancelRun(runId));
    runList.appendChild(item);
  }
}

async function cancelRun(runId) {
  if (!state.sessionId || !runId) return;
  if (!window.confirm(`Cancel run ${runId}? The durable record will be marked cancelled.`)) return;
  setStatus("Cancelling run");
  try {
    const response = await fetch(`/chat/sessions/${encodeURIComponent(state.sessionId)}/runs/${encodeURIComponent(runId)}/cancel`, { method: "POST" });
    if (!response.ok) throw new Error(`Run cancel failed: ${response.status}`);
    const payload = await response.json();
    state.runs = state.runs.map((run) => run.id === runId ? payload.run : run);
    renderRuns();
    addCard("run_cancelled", "Run cancelled by user.", { run_id: runId });
    setStatus("Ready");
  } catch (error) {
    setStatus("Cancel needs attention");
    addCard("error", error instanceof Error ? error.message : String(error), {});
  }
}

function renderFiles() {
  fileList.innerHTML = "";
  if (state.files.length === 0) {
    const empty = document.createElement("li");
    empty.textContent = "No files uploaded.";
    fileList.appendChild(empty);
    return;
  }
  for (const file of state.files) {
    const item = document.createElement("li");
    item.innerHTML = `
      <span class="file-node-name">${escapeText(file.name)}</span>
      <span class="file-node-meta">${escapeText(file.path)} · ${escapeText(file.mime_type)} · ${escapeText(file.size_bytes)} bytes</span>
    `;
    fileList.appendChild(item);
  }
}

function arrayBufferToBase64(buffer) {
  let binary = "";
  const bytes = new Uint8Array(buffer);
  const chunkSize = 8192;
  for (let index = 0; index < bytes.length; index += chunkSize) {
    binary += String.fromCharCode(...bytes.subarray(index, index + chunkSize));
  }
  return btoa(binary);
}

async function uploadCloudFile(file) {
  const sessionId = await ensureSession();
  const response = await fetch(`/chat/sessions/${sessionId}/files/upload`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      name: file.name,
      path: `uploads/${file.name}`,
      mime_type: file.type || "application/octet-stream",
      content_base64: arrayBufferToBase64(await file.arrayBuffer())
    })
  });
  if (!response.ok) throw new Error(`File upload failed: ${response.status}`);
  const uploaded = await response.json();
  state.files.push(uploaded);
  renderFiles();
  addCard("trace", "Cloud file uploaded.", uploaded);
  return uploaded;
}

function artifactPreviewKind(artifact) {
  const path = String(artifact.path ?? "").toLowerCase();
  const mimeType = String(artifact.mime_type ?? "").toLowerCase();
  if (mimeType.startsWith("image/")) return "image";
  if (path.endsWith(".ipynb") || mimeType.includes("ipynb")) return "notebook";
  if (path.endsWith(".csv") || path.endsWith(".tsv") || mimeType === "text/csv") return "table";
  if (path.endsWith(".pdf") || mimeType === "application/pdf") return "pdf";
  if (path.endsWith(".html") || path.endsWith(".htm") || mimeType === "text/html") return "html";
  return "file";
}

function buildArtifactTree(artifacts) {
  const root = {};
  for (const artifact of artifacts) {
    const parts = String(artifact.path ?? artifact.name ?? "artifact").split("/").filter(Boolean);
    let current = root;
    const pathParts = [];
    for (const directory of parts.slice(0, -1)) {
      pathParts.push(directory);
      current[directory] ??= { type: "directory", name: directory, path: pathParts.join("/"), children: {} };
      current = current[directory].children;
    }
    const fileName = parts.at(-1) ?? artifact.name ?? "artifact";
    current[fileName] = {
      type: "file",
      id: artifact.id,
      name: artifact.name ?? fileName,
      path: artifact.path ?? fileName,
      mime_type: artifact.mime_type ?? "application/octet-stream",
      size_bytes: artifact.size_bytes ?? 0,
      preview_kind: artifact.preview_kind ?? artifactPreviewKind(artifact)
    };
  }
  return Object.keys(root).sort().map((name) => finalizeArtifactTreeNode(root[name]));
}

function finalizeArtifactTreeNode(node) {
  if (node.type === "directory") {
    return {
      type: "directory",
      name: node.name,
      path: node.path,
      children: Object.keys(node.children).sort().map((name) => finalizeArtifactTreeNode(node.children[name]))
    };
  }
  return node;
}

function renderArtifactTree() {
  artifactTree.innerHTML = "";
  state.artifactTree = buildArtifactTree(state.artifacts);
  if (state.artifactTree.length === 0) {
    const empty = document.createElement("li");
    empty.textContent = "No artifacts yet.";
    artifactTree.appendChild(empty);
    return;
  }
  for (const node of state.artifactTree) {
    artifactTree.appendChild(renderArtifactNode(node));
  }
}


function artifactIcon(kind) {
  const normalized = String(kind ?? "file").toLowerCase();
  if (normalized === "directory") {
    return `<svg class="artifact-node-icon" viewBox="0 0 16 16" aria-hidden="true"><path d="M2 4.5h4l1.1 1.5H14v6.5H2z" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/></svg>`;
  }
  if (normalized === "image") {
    return `<svg class="artifact-node-icon" viewBox="0 0 16 16" aria-hidden="true"><rect x="2.5" y="3" width="11" height="10" rx="1.5" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M4.5 11l2.6-2.8 2 2.1 1.3-1.4 1.6 2.1" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
  }
  if (normalized === "table") {
    return `<svg class="artifact-node-icon" viewBox="0 0 16 16" aria-hidden="true"><rect x="2.5" y="3" width="11" height="10" rx="1" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M2.5 6.5h11M6 3v10M10 3v10" fill="none" stroke="currentColor" stroke-width="1"/></svg>`;
  }
  return `<svg class="artifact-node-icon" viewBox="0 0 16 16" aria-hidden="true"><path d="M4 2.5h5l3 3v8H4z" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/><path d="M9 2.5v3h3" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/></svg>`;
}

function renderArtifactNode(node) {
  const item = document.createElement("li");
  if (node.type === "directory") {
    item.innerHTML = `<span class="artifact-node-name">${artifactIcon("directory")}${escapeText(node.name)}</span><span class="artifact-node-meta">${escapeText(node.path)}</span>`;
    const children = document.createElement("ul");
    for (const child of node.children ?? []) children.appendChild(renderArtifactNode(child));
    item.appendChild(children);
    return item;
  }
  const contentUrl = artifactContentPath(node.id);
  item.innerHTML = `
    <a class="artifact-node-name artifact-node-link" href="${escapeText(contentUrl)}" target="_blank" rel="noreferrer">${artifactIcon(node.preview_kind)}${escapeText(node.name)}</a>
    <span class="artifact-node-meta">${escapeText(node.path)} · ${escapeText(node.mime_type)}</span>
    <span class="artifact-node-preview">${escapeText(node.preview_kind)}</span>
    <span class="artifact-node-actions">
      <button class="artifact-preview-button" type="button">Preview</button>
    </span>
  `;
  item.querySelector(".artifact-preview-button").addEventListener("click", () => previewArtifact(node));
  return item;
}

function artifactContentPath(artifactId) {
  return `/chat/sessions/${encodeURIComponent(state.sessionId)}/artifacts/${encodeURIComponent(artifactId)}/content`;
}

function artifactPreviewPath(artifactId) {
  return `/chat/sessions/${encodeURIComponent(state.sessionId)}/artifacts/${encodeURIComponent(artifactId)}/preview`;
}

async function previewArtifact(node) {
  if (!state.sessionId || !node?.id) return;
  setStatus("Loading preview");
  artifactPreview.textContent = "Loading preview...";
  try {
    const response = await fetch(artifactPreviewPath(node.id));
    if (!response.ok) throw new Error(`Preview failed: ${response.status}`);
    renderArtifactPreview(await response.json());
    setStatus("Ready");
  } catch (error) {
    setStatus("Preview needs attention");
    const message = error instanceof Error ? error.message : String(error);
    artifactPreview.textContent = message;
    addCard("error", message, {});
  }
}

function renderArtifactPreview(preview) {
  if (preview.kind === "image") {
    artifactPreview.innerHTML = `
      <h3>${escapeText(preview.name)}</h3>
      <img class="artifact-preview-image" src="${escapeText(preview.content_url)}" alt="${escapeText(preview.name)}" />
    `;
    return;
  }
  if (preview.kind === "table") {
    const header = (preview.columns ?? []).map((column) => `<th>${escapeText(column)}</th>`).join("");
    const rows = (preview.rows ?? []).map((row) => `<tr>${row.map((cell) => `<td>${escapeText(cell)}</td>`).join("")}</tr>`).join("");
    artifactPreview.innerHTML = `
      <h3>${escapeText(preview.name)}${preview.truncated ? " · preview truncated" : ""}</h3>
      <table class="artifact-preview-table"><thead><tr>${header}</tr></thead><tbody>${rows}</tbody></table>
    `;
    return;
  }
  if (preview.kind === "text") {
    artifactPreview.innerHTML = `
      <h3>${escapeText(preview.name)}${preview.truncated ? " · preview truncated" : ""}</h3>
      <pre class="artifact-preview-text">${escapeText(preview.content)}</pre>
    `;
    return;
  }
  artifactPreview.innerHTML = `
    <h3>${escapeText(preview.name ?? "Artifact")}</h3>
    <a class="artifact-node-link" href="${escapeText(preview.content_url)}" target="_blank" rel="noreferrer">Open artifact</a>
  `;
}


function focusPlanStep(stepId) {
  if (!stepId) return;
  const cards = Array.from(stream.querySelectorAll(".event-card"));
  const target = cards.find((card) => card.dataset.stepId === String(stepId));
  for (const card of cards) card.classList.remove("is-focused");
  if (!target) {
    setStatus("No task trace yet");
    return;
  }
  target.classList.add("is-focused");
  target.setAttribute("tabindex", "-1");
  target.scrollIntoView({ block: "center", behavior: "smooth" });
  target.focus({ preventScroll: true });
  toggleJumpToLatest();
}

function renderPlan() {
  planList.innerHTML = "";
  if (state.planSteps.length === 0) {
    const empty = document.createElement("li");
    empty.textContent = "No plan yet.";
    planList.appendChild(empty);
    return;
  }
  for (const step of state.planSteps) {
    const item = document.createElement("li");
    const status = step.status ?? "pending";
    const taskId = step.id ?? "";
    const taskTitle = step.title ?? step.id ?? "Plan step";
    const checkGlyph = status === "completed" ? "✓" : status === "failed" ? "!" : "";
    item.dataset.taskId = taskId;
    item.setAttribute("role", "button");
    item.setAttribute("tabindex", "0");
    item.setAttribute("aria-label", `Focus task ${taskTitle}`);
    item.addEventListener("click", () => focusPlanStep(taskId));
    item.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        focusPlanStep(taskId);
      }
    });
    item.innerHTML = `
      <span class="plan-step-check ${escapeText(status)}" aria-hidden="true">${escapeText(checkGlyph)}</span>
      <span class="plan-step-title ${escapeText(status)}">${escapeText(step.title ?? step.id ?? "Plan step")}</span>
      <span class="plan-step-status ${escapeText(status)}">${escapeText(status)}</span>
      <button class="plan-step-archive-button destructive-action-button" type="button" aria-label="Archive task ${escapeText(taskTitle)}">Archive task</button>
      ${step.error ? `<span class="plan-step-error">${escapeText(step.error)}</span>` : ""}
    `;
    item.querySelector(".plan-step-archive-button").addEventListener("click", (event) => {
      event.stopPropagation();
      archiveTask(taskId);
    });
    planList.appendChild(item);
  }
}

async function archiveTask(taskId) {
  if (!state.sessionId || !taskId) return;
  if (!window.confirm(`Archive task ${taskId}? Historical traces will remain readable.`)) return;
  const previousPlanSteps = [...state.planSteps];
  state.planSteps = state.planSteps.filter((step) => step.id !== taskId);
  renderPlan();
  setStatus("Archiving task");
  try {
    const response = await fetch(`/chat/sessions/${encodeURIComponent(state.sessionId)}/tasks/${encodeURIComponent(taskId)}`, { method: "DELETE" });
    if (!response.ok) throw new Error(`Task archive failed: ${response.status}`);
    setStatus("Ready");
    addCard("trace", "Task archived.", { session_id: state.sessionId, task_id: taskId });
  } catch (error) {
    state.planSteps = previousPlanSteps;
    renderPlan();
    setStatus("Archive needs attention");
    addCard("error", error instanceof Error ? error.message : String(error), {});
  }
}

function updatePlanStep(stepId, status, error = null) {
  if (!stepId) return;
  let step = state.planSteps.find((candidate) => candidate.id === stepId);
  if (!step) {
    step = { id: stepId, title: stepId, status: "pending" };
    state.planSteps.push(step);
  }
  step.status = status;
  step.error = error;
  renderPlan();
}

function handleAgentEvent(event) {
  switch (event.type) {
    case "assistant_delta":
      state.assistantBuffer += event.content ?? "";
      upsertAssistantDeltaCard(event.content, event.metadata);
      break;
    case "plan_created":
      state.planSteps = Array.isArray(event.metadata?.steps)
        ? event.metadata.steps.map((step, index) => ({
            id: step.id ?? `step-${index + 1}`,
            title: step.title ?? step.id ?? `Step ${index + 1}`,
            status: step.status ?? "pending",
            error: step.error ?? null
          }))
        : [];
      renderPlan();
      addCard("plan_created", event.content ?? "Plan created.", event.metadata);
      break;
    case "plan_step_started":
      updatePlanStep(event.metadata?.step_id, "running");
      addCard("plan_step_started", event.content ?? event.metadata?.step_id ?? "Plan step started.", event.metadata);
      break;
    case "plan_step_completed":
      updatePlanStep(event.metadata?.step_id, "completed");
      addCard("plan_step_completed", event.content ?? event.metadata?.step_id ?? "Plan step completed.", event.metadata);
      break;
    case "plan_step_failed":
      updatePlanStep(event.metadata?.step_id, "failed", event.metadata?.error ?? event.content ?? null);
      addCard("plan_step_failed", event.content ?? event.metadata?.step_id ?? "Plan step failed.", event.metadata);
      break;
    case "retrieval_started":
    case "retrieval_completed":
    case "tool_call_started":
    case "tool_result":
    case "execution_started":
    case "execution_completed":
      addCard(event.type, event.content, event.metadata);
      break;
    case "artifact_created":
      state.artifacts.push(event.metadata ?? {});
      renderArtifactTree();
      addCard("artifact_created", event.metadata?.name ?? "Artifact created", event.metadata);
      break;
    case "final_answer":
      finishLiveAssistantCard();
      addCard("final_answer", event.content, event.metadata);
      break;
    case "error":
    case "failure_converged":
      finishLiveAssistantCard();
      addCard(event.type, event.content ?? event.metadata?.recommendation ?? "Needs attention", event.metadata);
      break;
    case "done":
      finishLiveAssistantCard();
      setStatus(event.metadata?.ok === false ? "Needs attention" : "Ready");
      break;
    default:
      addCard(event.type, event.content, event.metadata);
  }
}

function parseSseChunk(buffer, onEvent) {
  const blocks = buffer.split("\n\n");
  const remainder = blocks.pop() ?? "";
  for (const block of blocks) {
    const data = block.split("\n").filter((line) => line.startsWith("data:")).map((line) => line.slice(5).trim()).join("\n");
    if (!data) continue;
    onEvent(JSON.parse(data));
  }
  return remainder;
}

async function ensureSession() {
  if (state.sessionId) return state.sessionId;
  const response = await fetch("/chat/sessions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({})
  });
  if (!response.ok) throw new Error(`Session create failed: ${response.status}`);
  const payload = await response.json();
  state.sessionId = payload.id;
  rememberActiveSession(state.sessionId);
  await loadSessions().catch(() => {});
  return state.sessionId;
}

async function streamMessage(message) {
  const sessionId = await ensureSession();
  const response = await fetch(`/chat/sessions/${sessionId}/messages`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
    body: JSON.stringify({ message, files: state.files.map((file) => file.path) })
  });
  if (!response.ok || !response.body) throw new Error(`SSE request failed: ${response.status}`);

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    buffer = parseSseChunk(buffer, handleAgentEvent);
  }
  buffer += decoder.decode();
  parseSseChunk(buffer + "\n\n", handleAgentEvent);
}

async function createReplayLink() {
  const sessionId = await ensureSession();
  const response = await fetch(`/chat/sessions/${sessionId}/replay`, {
    method: "POST",
    headers: { "Content-Type": "application/json" }
  });
  if (!response.ok) throw new Error(`Replay create failed: ${response.status}`);
  const payload = await response.json();
  // Replay links use /replay/<share-id>.
  const replayViewPath = "/replay/" + payload.id + "/view";
  const url = new URL(replayViewPath, window.location.href).toString();
  replayLink.innerHTML = `<a href="${escapeText(replayViewPath)}" target="_blank" rel="noreferrer">${escapeText(url)}</a>`;
  if (navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(url).catch(() => {});
  }
  return url;
}

input.addEventListener("keydown", (event) => {
  if (event.isComposing) return;
  if (event.key === "Enter" && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) {
    event.preventDefault();
    form.requestSubmit();
  }
});

stream.addEventListener("scroll", toggleJumpToLatest);
jumpToLatestButton.addEventListener("click", () => scrollToLatest({ smooth: true }));
toggleRightDrawerButton.addEventListener("click", toggleRightDrawer);
closeRightDrawerButton.addEventListener("click", () => setRightDrawerOpen(false, { userInitiated: true }));
drawerBackdrop.addEventListener("click", () => setRightDrawerOpen(false, { userInitiated: true }));
window.addEventListener("resize", applyResponsiveDrawerMode);

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const message = input.value.trim();
  if (!message) return;
  input.value = "";
  sendButton.disabled = true;
  setStatus("Streaming");
  addCard("user_message", message, {}, { forceScroll: true });
  try {
    await streamMessage(message);
    await loadRuns().catch(() => {});
    await loadSessions().catch(() => {});
  } catch (error) {
    setStatus("Connection needs attention");
    addCard("error", error instanceof Error ? error.message : String(error), {});
  } finally {
    sendButton.disabled = false;
  }
});

replayButton.addEventListener("click", async () => {
  replayButton.disabled = true;
  setStatus("Creating replay");
  try {
    const url = await createReplayLink();
    setStatus("Replay ready");
    addCard("trace", "Replay snapshot created.", { url });
  } catch (error) {
    setStatus("Replay needs attention");
    addCard("error", error instanceof Error ? error.message : String(error), {});
  } finally {
    replayButton.disabled = false;
  }
});

fileUploadInput.addEventListener("change", async () => {
  const files = Array.from(fileUploadInput.files ?? []);
  if (files.length === 0) return;
  fileUploadInput.disabled = true;
  setStatus("Uploading files");
  try {
    for (const file of files) {
      await uploadCloudFile(file);
    }
    await loadSessions().catch(() => {});
    setStatus("Ready");
  } catch (error) {
    setStatus("Upload needs attention");
    addCard("error", error instanceof Error ? error.message : String(error), {});
  } finally {
    fileUploadInput.value = "";
    fileUploadInput.disabled = false;
  }
});

renderFiles();
renderArtifactTree();
renderPlan();
applyResponsiveDrawerMode();
restoreInitialSession().catch((error) => addCard("error", error instanceof Error ? error.message : String(error), {}));
"""

FUSION_FAVICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" role="img" aria-label="Biomni Fusion"><rect width="64" height="64" rx="14" fill="#F8FAFC"/><path d="M12 42c9-18 23-27 40-30" stroke="#334155" stroke-width="4" stroke-linecap="round" fill="none"/><circle cx="24" cy="28" r="9" fill="#166534" fill-opacity="0.9"/><circle cx="42" cy="38" r="10" fill="#475569" fill-opacity="0.78"/><path d="M18 49h28" stroke="#E2E8F0" stroke-width="4" stroke-linecap="round"/></svg>"""
