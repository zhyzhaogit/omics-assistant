# Omics Assistant Design

## Source of truth
- Status: Active (Step 1 editorial workbench cutover)
- Brand refreshed: 2026-10-19. Design system updated for the 4-theme HSL editorial scientific workbench in `services/fusion_web/`.
- Primary product surfaces: React workbench (`/app/`), login (`/login`), project home (`/app/projects/:projectId`), all tasks (`/app/projects/:projectId/tasks`), task detail thread (`/app/projects/:projectId/tasks/:taskId`), skills hub (`/app/skills`), settings (`/app/settings`), multi-tab docked file/trace/report viewer, inspector (`Todo` / `Results` / `Compute`), replay snapshots (`/replay/:share_id/view`).
- The legacy HTML shell (`services/fusion_api/app/ui.py`) remains at `/legacy` strictly as the transition shadow surface until cutover verification completes.
- Evidence reviewed:
  - `services/fusion_web/src/index.css` & `services/fusion_web/tailwind.config.ts` — authoritative 4-theme HSL token definitions.
  - `services/fusion_web/src/main.tsx` — self-hosted `@fontsource` typography imports (zero external Google Fonts requests).
  - `services/fusion_web/src/pages/` & `services/fusion_web/src/components/` — active React workbench implementation.

## Brand
- Product name: 组学助手 / Omics Assistant. Use plain, descriptive language for multi-omics analysis; do not imply scientific certification or limit the product to RNA-seq.
- Current product entrypoint: `/app/`, implemented in `services/fusion_web/`. The upstream Biomni A1 name is attribution only, never the workbench brand. Persistent deployment/configuration identifiers are intentionally unchanged; see `docs/product-rebrand-2026-10-19.md`.
- Personality: academic, editorial, rigorous, precise, calm, and clinical; a warm paper-first professional scientific dashboard for doctors, researchers, and bioinformatics operators, with an equally legible dark mode.
- Trust signals: explicit runtime boundaries, reproducible traces, SHA-256 provenance, separate `STDOUT`/`STDERR` panes, stop-proof receipts, workspace/artifact visibility, restrained color, deterministic status states.
- Avoid: visible upstream product branding in UI chrome, external font CDNs, hardcoded `bg-white`/hex/slate classes that break dark themes, decorative gradients, playful motion, and UI colors that distort heatmaps, UMAPs, volcano plots, or spatial figures.

## Product goals
- Build Omics Assistant around the upstream Biomni A1/Python runtime without claiming ownership of the upstream implementation; Fusion UI/API is the orchestrating product shell.
- Make long-running cancer spatial multi-omics workflows understandable through live SSE traces, HITL plan approvals, task checklists, docked file/code/report viewers, and versioned deliverables.
- Reduce cognitive load with a clear project-first hierarchy and progressive disclosure of execution traces and intermediate files.
- Keep `AGENTS.md` #1 hard cutover clean on the React frontend with zero dual-UI fallbacks or compatibility shims.

## Information architecture
- Persistent desktop shell (`>=1280px`):
  - `IconRail` (`60px`): `BrandLogo`, Projects, Skills, Help popover (shortcuts + capability modal), Profile popover (Settings + Logout).
  - Collapsible `ProjectSidebar` (`261px` → `40px`; hidden on `/app/skills`, `/app/settings`, and Focus Mode via `Cmd/Ctrl+.`; auto-collapses when opening `DockedFileViewer` below `1440px`): project switcher, `All recent tasks`, `Search (Ctrl+K)`, sortable/filterable `Tasks` (`#session-list`), and `Drive` (`Uploads` / `Results` tabs, `#file-upload-input`, drag-to-composer chips).
  - `<main>` routes (BrowserRouter mounted at root, no `basename="/app"` so `/login` renders cleanly):
    - `/app/projects/:projectId` → `ProjectHomePage` (editorial serif greeting, centered `PromptComposer`, real runtime/executor capability summary popover, featured `rna_seq_mini` one-click card, collapsible capability/template grid).
    - `/app/projects/:projectId/tasks` → `AllTasksPage` (searchable, status-filterable project task table with share/rename/delete).
    - `/app/projects/:projectId/tasks/:taskId` → `TaskDetailPage` (`46px` header with breadcrumb, inline rename, `Share`, `Layout`, run status pill + elapsed timer, telemetry capsule, `Packages`; `#center-pane` thread with `PlanApprovalCard`, `GovernanceCaveatBanner`, `AnalysisOverviewCard`, `TraceAccordion`, `MarkdownRenderer`, assistant action bar, `PromptComposer`; resizable `DockedFileViewer` with multi-tab `artifact`/`file`/`trace`/`report`; resizable `TaskInspector` `#right-pane` `255..520px` with toggleable `Todo` `#plan-list`, `Results` `#artifact-tree`, and `Compute` sections).
    - `/app/skills` → `SkillsPage` (loaded runtime skills + builtin/custom prompt templates hub).
    - `/app/settings` → `SettingsPage` (`profile`, `personalization` 4-theme + `zh`/`en` selector + inspector defaults, `projects`, `compute`, read-only `connectors`).
- Tablet / Mobile (`<1280px`): compact top header with `BrandLogo`, slide-over navigation drawer (`IconRail` + `ProjectSidebar`), and `<768px` slide-over inspector drawer on task threads.
- Global modals mounted inside `<BrowserRouter>`: `ToastHost`, `ActionDialog`, `SearchCommandModal` (`Cmd/Ctrl+K`), `ProjectModals`, `ShareSessionModal` (`/replay/:share_id/view` create/list/revoke + dossier export), `ProjectPackagesModal`, `AllCapabilitiesModal`.

## Visual language — 4-theme HSL token system
All surfaces, borders, text, prose, and syntax highlights consume CSS custom properties in `services/fusion_web/src/index.css` mapped in `tailwind.config.ts`. Four combinations are supported via classes on `<html>` (`applyThemeToHtml`, persisted per user under `localStorageKeyForUser('uiPrefs', userId)`):

- **Classic Light** (`.theme-classic.light`, default):
  - `--background`: `48 24% 96%` (warm editorial paper)
  - `--foreground`: `30 10% 15%`
  - `--sidebar-background`: `48 20% 92%`
  - `--rail-background`: `44 19% 92%`
  - `--primary`: `62 74% 67%` (restrained lime accent mark & primary CTAs, `--primary-foreground: 0 0% 0%`)
  - `--primary-text` / `--link`: `55 65% 38%`
  - `--muted`: `48 15% 93%`, `--muted-foreground`: `30 10% 35%`
  - `--border`: `0 0% 0%` (crisp 1px structural rules on `.biomni-box` and `.biomni-border-{r,l,b,t}`)
- **Classic Dark** (`.theme-classic.dark`):
  - `--background`: `30 8% 10%`, `--card`: `30 8% 12%`, `--sidebar-background`: `30 8% 13%`, `--rail-background`: `30 8% 11%`
  - `--foreground`: `48 20% 92%`, `--muted`: `30 8% 17%`, `--muted-foreground`: `48 10% 64%`
  - `--border`: `48 12% 35%`, `--primary`: `62 74% 62%`, `--primary-text` / `--link`: `62 65% 70%`
- **Modern Light** (`.theme-modern.light`): softens `--border` to `35 10% 76%`, elevates `--card`/`--popover` to `48 20% 98%`/`99%`, and adds subtle `0 2px 10px rgba(0, 0, 0, 0.04)` depth to `.biomni-box`.
- **Modern Dark** (`.theme-modern.dark`): `--border: 35 8% 28%`, `--sidebar-border: 30 8% 22%`, subtle `0 2px 10px rgba(0, 0, 0, 0.25)` on `.biomni-box`.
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
- `STDOUT` and `STDERR` are always rendered as separate panes with zero `stdout || stderr` fallback.
- Artifact previews render HTML inside `<iframe sandbox="allow-scripts">` (never `allow-same-origin`) with CSP and `referrerpolicy="no-referrer"`, PDF inline with fallback download, and Markdown through `MarkdownRenderer` with `allowElement` and no `rehypeRaw`/`dangerouslySetInnerHTML`.
- All destructive actions route through `ActionDialog` (`z-[130]` above `z-[100]` modals); zero `window.alert`/`window.confirm`/`window.prompt`.
- No auth tokens or unscoped keys in `localStorage`; per-user preferences use `localStorageKeyForUser(key, userId)`.
- Scroll-to-bottom pill anchors above `PromptComposer` without overlapping message prose.

## Quality & verification gates
- Offline: `npm --prefix services/fusion_web run typecheck`, `npm --prefix services/fusion_web test`, `npm --prefix services/fusion_web run build`, `ruff check . && ruff format --check .`, `BIOMNI_FUSION_DB_PATH='' .venv/bin/python -m pytest --ignore=tests/test_cbioportal_requests.py -q`.
- Live: `curl --fail http://127.0.0.1:18002/health`, `python3 scripts/smoke_dev_stack.py`, Playwright smoke (`scripts/smoke/fusion_ui.py`), and visual inspection across Classic/Modern × Light/Dark, `zh`/`en`, `1280×800`, and `390×844`.
