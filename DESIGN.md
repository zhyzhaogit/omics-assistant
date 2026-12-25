# Omics Assistant Design

## Source of truth
- Status: Active (v2.1.1 GA — Original Brand Visual System, Native Tool-Calling Runtime, Study Hub, Multi-Omics Governance, PI Sign-off & Executable Research Protocols)
- Brand refreshed: 2026-12-22. Original Omics Assistant 4-theme HSL scientific workbench in `services/fusion_web/`, unified across Login, Replay snapshots, and exported Research Dossier `REPORT.html`.
- Primary product surfaces: React workbench (`/app/`), login (`/login`), Study Hub project home (`/app/projects/:projectId`), all tasks (`/app/projects/:projectId/tasks`), task detail thread (`/app/projects/:projectId/tasks/:taskId`), Executable Research Protocols Hub (`/app/protocols`), skills hub (`/app/skills`), settings (`/app/settings`), RDKit Molecule & Druglikeness Studio modal, virtualized 20,000+ row tabular explorer, PI Scientist Sign-off & qPCR Validation Primers panel, multi-tab docked file/trace/report viewer, inspector (`Todo` / `Results` / `Notes` / `Compute` live telemetry), replay snapshots (`/replay/:share_id/view`), and Research Dossier `REPORT.html`.
- Evidence reviewed:
  - `services/fusion_web/src/index.css` & `services/fusion_web/tailwind.config.ts` — authoritative 4-theme HSL token definitions (`.theme-paper.light`, `.theme-paper.dark`, `.theme-slate.light`, `.theme-slate.dark`) and `.oa-*` surface utilities.
  - `services/fusion_web/src/main.tsx` — self-hosted `@fontsource` typography imports (zero external Google Fonts requests).
  - `services/fusion_web/src/pages/` & `services/fusion_web/src/components/` — active React workbench implementation.

## Brand
- Product name: 组学助手 / Omics Assistant. Use plain, descriptive language for multi-omics analysis; do not imply scientific certification or limit the product to RNA-seq.
- Current product entrypoint: `/app/`, implemented in `services/fusion_web/`. The upstream Biomni A1 name is attribution only, never the workbench brand. Persistent deployment/configuration identifiers are intentionally unchanged; see `docs/product-rebrand-2026-10-19.md`.
- Personality: academic, editorial, rigorous, precise, calm, and clinical; a warm mineral-paper professional scientific dashboard for doctors, PIs, researchers, and bioinformatics operators, paired with neutral Clinical Slate and dark observatory modes.
- Signature palette: **Clinical Botanical Teal (`#0E5A4D`)** + **Warm Mineral Paper (`#F7F8F5`)** + **Amber Seal (`#B26A10` / `#F3AE3D`) provenance accents** + **refined graphite hairlines** (never brutalist `#000000` borders or fluorescent lime).
- Trust signals: explicit runtime boundaries, reproducible traces, SHA-256 provenance, Amber Seal sign-off badges, separate `STDOUT`/`STDERR` panes, stop-proof receipts, workspace/artifact visibility, deterministic pre-flight validation gates.
- Avoid: visible upstream product branding in UI chrome, `.biomni-*` CSS classes, external font CDNs, hardcoded `bg-white`/hex/slate classes that break dark themes, decorative gradients, playful motion, and UI colors that distort heatmaps, UMAPs, volcano plots, or spatial figures.

## Product goals
- Build Omics Assistant around the upstream Biomni A1/Python runtime without claiming ownership of the upstream implementation; Fusion UI/API is the orchestrating product shell.
- Make long-running cancer spatial multi-omics workflows understandable through Study Hub pre-flight contracts, live SSE traces, HITL plan approvals, task checklists, docked file/code/report viewers, and versioned deliverables.
- Reduce cognitive load with a clear project-first Study Hub hierarchy and progressive disclosure of execution traces and intermediate files.
- Keep `AGENTS.md` #1 hard cutover clean on the React frontend with zero dual-UI fallbacks or compatibility shims.

## Information architecture
- Persistent desktop shell (`>=1280px`):
  - `IconRail` (`60px`): `BrandLogo`, Projects, Protocols (`/app/protocols`), Skills (`/app/skills`), Help popover (shortcuts + capability modal), Profile popover (Settings + Logout).
  - Collapsible `ProjectSidebar` (`261px` → `40px`; hidden on `/app/skills`, `/app/settings`, and Focus Mode via `Cmd/Ctrl+.`; auto-collapses when opening `DockedFileViewer` below `1440px`): project switcher, `All recent tasks`, `Search (Ctrl+K)`, sortable/filterable `Tasks` (`#session-list`), and `Drive` (`Uploads` / `Results` tabs, `#file-upload-input`, drag-to-composer chips).
  - `<main>` routes (BrowserRouter mounted at root, no `basename="/app"` so `/login` renders cleanly):
    - `/app/projects/:projectId` → `ProjectHomePage` (**Study Hub / `课题研究台`**: project asset overview bar for Shared Drive files, locked Python/R packages, signed reports, and approved memories; dual-entry switcher combining natural-language `PromptComposer` exploration + **Guided Study Launchpad / `结构化课题立项向导`** with Shared Drive CSV/TSV binding, deterministic pre-flight sample/confounding checks, `ResearchContract` lock, and governed run launch; featured `rna_seq_mini` card; collapsible capability grid; Shared Drive).
    - `/app/projects/:projectId/tasks` → `AllTasksPage` (searchable, status-filterable project task table with stale `:projectId` URL normalization and share/rename/delete).
    - `/app/projects/:projectId/tasks/:taskId` → `TaskDetailPage` (`46px` header with breadcrumb, inline rename, `Share`, `Layout`, run status pill + elapsed timer, telemetry capsule, `Packages`; `#center-pane` thread with `PlanApprovalCard`, `GovernanceCaveatBanner`, `AnalysisOverviewCard`, `TraceAccordion`, `MarkdownRenderer`, keyboard/touch-accessible action bars, `PromptComposer`; resizable `DockedFileViewer`; resizable `TaskInspector` `#right-pane` `255..520px` with `Todo`, `Results`, `Notes` with `beforeunload`/`pagehide` keepalive flush, `Memories`, and `Compute`).
    - `/app/skills` → `SkillsPage` (loaded runtime skills + builtin/custom SKILL.md hub).
    - `/app/settings` → `SettingsPage` (`profile`, `personalization` 4-theme `Paper`/`Clinical Slate` × `Light`/`Dark` + `zh`/`en` selector + inspector defaults + custom instructions, `memories`, `projects`, `compute`, read-only `connectors`).
- Tablet / Mobile (`<1280px`): compact top header with `BrandLogo`, slide-over navigation drawer (`IconRail` + `ProjectSidebar`), and `<768px` slide-over inspector drawer on task threads.
- Global modals mounted inside `<BrowserRouter>`: `ToastHost`, `ActionDialog`, `SearchCommandModal` (`Cmd/Ctrl+K` with localized Project Shared Drive vs Task file disambiguation), `ProjectModals`, `ShareSessionModal`, `ProjectPackagesModal`, `AllCapabilitiesModal`.

## Visual language — 4-theme HSL token system (`Paper` / `Clinical Slate` × `Light` / `Dark`)
All surfaces, hairlines, text, prose, and syntax highlights consume CSS custom properties in `services/fusion_web/src/index.css` mapped in `tailwind.config.ts`. Four combinations are supported via classes on `<html>` (`applyThemeToHtml`, persisted per user under `localStorageKeyForUser('uiPrefs', userId)` and synced to `user_preferences.theme_mode`):

- **Mineral Paper Light** (`.theme-paper.light`, default):
  - `--background`: `80 16% 97%` (`#F7F8F5` Warm Mineral Paper), `--card`: `75 20% 99%`
  - `--foreground`: `185 24% 13%`, `--muted-foreground`: `185 11% 38%`
  - `--sidebar-background`: `84 14% 94%`, `--rail-background`: `160 15% 92%`
  - `--primary`: `170 73% 20%` (`#0E5A4D` Clinical Botanical Teal, `--primary-foreground: 80 25% 98%`)
  - `--seal`: `35 84% 38%` (Amber Seal provenance accents on `.oa-seal-badge`)
  - `--hairline`: `184 13% 80%`, `--border`: `188 18% 28%` (refined graphite hairlines on `.oa-box` and `.oa-border-{r,l,b,t}`)
- **Mineral Paper Dark** (`.theme-paper.dark`):
  - `--background`: `185 14% 9%`, `--card`: `185 13% 12%`, `--sidebar-background`: `185 13% 11%`, `--rail-background`: `185 15% 8%`
  - `--foreground`: `80 18% 93%`, `--muted-foreground`: `180 8% 66%`
  - `--primary`: `168 58% 42%`, `--seal`: `38 88% 60%`, `--hairline`: `185 12% 22%`
- **Clinical Slate Light** (`.theme-slate.light`):
  - `--background`: `210 20% 97%`, `--card`: `0 0% 100%` (pure neutral white plot canvas with zero color cast), `--hairline`: `212 16% 81%`, subtle studio elevation on `.oa-box`.
- **Clinical Slate Dark** (`.theme-slate.dark`):
  - `--background`: `216 22% 10%`, `--card`: `216 20% 13%`, `--hairline`: `215 16% 23%`, subtle observatory elevation on `.oa-box`.
- **Syntax highlighting**: `.dark .hljs*` overrides ensure code blocks inside `TraceAccordion`, `DockedFileViewer`, and `MarkdownRenderer` stay high-contrast in dark mode.
- **Typography** (self-hosted via `@fontsource/*`, zero CDN links):
  - Serif editorial headings: `"Newsreader", "Noto Serif SC", Georgia, serif`
  - Sans UI & prose: `"Inter", "PingFang SC", "Microsoft YaHei", system-ui, sans-serif` (`14px` / `1.5` baseline)
  - Monospace code/logs/IDs: `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace`
- **Viewport lock**: `html, body, #root` enforce `overflow: hidden; height: 100%; width: 100%` so panes scroll internally and `PromptComposer` remains reachable without outer document scrolling.
- **Reduced motion**: `@media (prefers-reduced-motion: reduce)` collapses transitions and animations.

## Key interaction & accessibility contracts
- `useI18n()` (`zh` default, `en` exact parity) covers all visible UI chrome; zero mixed English/Chinese literals.
- `Cmd/Ctrl+K` toggles `SearchCommandModal` (single listener inside `SearchCommandModal`); `Cmd/Ctrl+.` toggles Focus Mode; `Escape` closes active modals/drawers.
- Action buttons in task rows, inspector files/artifacts, and thread prompts support both keyboard focus (`focus-within`/`group-focus-within`) and touch viewports (`@media (hover: none)`).
- Session notes flush pending edits via `keepalive: true` on `beforeunload`/`pagehide`.
- `STDOUT` and `STDERR` are always rendered as separate panes with zero `stdout || stderr` fallback.
- Artifact previews render HTML inside `<iframe sandbox="allow-scripts">` (never `allow-same-origin`) with CSP and `referrerpolicy="no-referrer"`, PDF inline with fallback download, and Markdown through `MarkdownRenderer` with `allowElement` and no `rehypeRaw`/`dangerouslySetInnerHTML`.
- All destructive actions route through `ActionDialog` (`z-[130]` above `z-[100]` modals); zero `window.alert`/`window.confirm`/`window.prompt`.
- No auth tokens or unscoped keys in `localStorage`; per-user preferences use `localStorageKeyForUser(key, userId)`.

## Quality & verification gates
- Offline: `npm --prefix services/fusion_web run typecheck`, `npm --prefix services/fusion_web test`, `npm --prefix services/fusion_web run build`, `ruff check . && ruff format --check .`, `BIOMNI_FUSION_DB_PATH='' .venv/bin/python -m pytest -q`.
- Live: `curl --fail http://127.0.0.1:18002/health`, `python3 scripts/smoke_dev_stack.py`, Playwright smoke (`scripts/smoke/fusion_ui.py`), and visual inspection across Paper/Clinical Slate × Light/Dark, `zh`/`en`, `1280×800`, and `390×844`.
