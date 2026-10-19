# Omics Assistant Design

## Source of truth
- Status: Active
- Brand refreshed: 2026-10-19. The visual principles below were first recorded on 2026-05-16; references to the shadow shell describe that legacy surface, not the current React implementation.
- Primary product surfaces: React workbench (`/app/`), login, SSE chat stream, session history, cloud files, execution traces, plan/to-do state, artifact tree and previews, replay snapshots. The legacy HTML shell remains at `/legacy`.
- Evidence reviewed:
  - `services/fusion_web/src/` and `services/fusion_web/index.html` — current product shell, style tokens and embedded icon.
  - `services/fusion_api/app/ui.py` and `tests/test_fusion_api_ui.py` — legacy shell and its contract tests.
  - `figs/biomni_logo.png` — retained upstream asset, not the current product logo.

## Brand
- Product name: 组学助手 / Omics Assistant. Use plain, descriptive language for multi-omics analysis; do not imply scientific certification or limit the product to RNA-seq.
- Current product entrypoint: `/app/`, implemented in `services/fusion_web/`. The upstream Biomni A1 name is attribution, not the workbench brand. Persistent deployment/configuration identifiers are intentionally unchanged; see `docs/product-rebrand-2026-10-19.md`.
- Personality: academic, rigorous, precise, calm, and clinical; a light-first professional scientific dashboard for doctors, researchers, and bioinformatics operators rather than a dark IDE terminal.
- Trust signals: explicit runtime boundaries, reproducible traces, workspace/artifact visibility, scientific data readability, restrained color, deterministic status states.
- Avoid: dark terminal aesthetics, warm consumer-card UI, large gradients, heavy shadows, excessive borders/padding, decorative saturation, playful motion, and UI that competes with heatmaps, UMAPs, spatial plots, or other scientific outputs.

## Product goals
- Goals:
  - Build Omics Assistant around the upstream Biomni A1/Python runtime without claiming ownership of the upstream implementation; Fusion UI/API is the orchestrating product shell.
  - Make long-running cancer spatial multi-omics workflows understandable through live SSE traces, plan status, files, and artifacts.
  - Reduce cognitive load for researchers monitoring retrieval, tool calls, Python/R/Bash execution, failure convergence, and generated outputs.
  - Preserve shadow deployment and rollback safety while evolving toward independent runtime and executor services.
- Non-goals:
  - Do not replace Biomni A1 with biomni-lite's TypeScript ChatAgent.
  - Do not obscure tool/runtime details behind a generic chat-only interface.
  - Do not optimize for a low-density marketing landing page.
- Success signals:
  - Researchers can see what the agent is doing, what changed, what failed, and what files were produced without switching tools.
  - Real SSE, file upload, artifact preview, replay, and executor smoke tests remain reliable.
  - New UI decisions can be checked against this design contract in tests and reviews.

## Personas and jobs
- Primary personas:
  - Computational biologists and cancer researchers analyzing scRNA-seq, spatial transcriptomics, and multi-omics outputs.
  - Bioinformatics engineers operating Biomni tools, runtime, executor, workspace, and data-lake boundaries.
  - Translational research teams reviewing traces and reproducible artifacts.
- User jobs:
  - Start or resume an analysis session.
  - Upload or reference input datasets.
  - Ask Omics Assistant to plan, retrieve context, execute tools/code, and generate results.
  - Monitor live traces and diagnose tool or credential/configuration failures.
  - Inspect artifacts, previews, and replay snapshots.
- Key contexts of use: long desktop sessions, clinical/research workstations, large file trees, multi-step workflows, frequent log inspection, and visual review of scientific plots where UI color must not distort interpretation.

## Information architecture
- Primary navigation: three-pane persistent workbench.
  - Left sidebar: Quick Tasks/session history, Cloud Files, Results, Preview.
  - Center workspace: current session header, connection status, SSE event stream, composer.
  - Right drawer: trace explanation, Plan/To-Do, Replay snapshot, safety posture.
- Core routes/screens:
  - `/` Fusion workbench.
  - `/ui/fusion.css` and `/ui/fusion.js` static shell assets.
  - `/chat/sessions/*` APIs for sessions, messages, files, artifacts, plan, replay.
- Content hierarchy: active analysis and live traces dominate; session/file/artifact navigation supports the work; safety and replay are secondary but always discoverable.

## Design principles
- Principle 1: Scientific cockpit over chat decoration. Every visible surface should help monitor a biomedical workflow, not market the product.
- Principle 2: High-density without chaos. Use compact spacing, small type, hard separators, and predictable columns to keep many traces/files visible.
- Principle 3: Runtime transparency. Retrieval, tools, execution, artifacts, errors, and failure convergence should be distinct event states with clear metadata.
- Principle 4: Output-safe color. Keep interface accents restrained so biological heatmaps, plots, and tables remain visually authoritative.
- Tradeoffs: prefer dense desktop productivity over spacious mobile-first aesthetics; prefer flat hard-lined panels over card shadows; prefer explicit status text over decorative animation.

## Visual language
- Color:
  - `Background-App`: `#F8FAFC` global canvas.
  - `Surface-Panel`: `#FFFFFF` left/right panels and composer surfaces.
  - `Surface-Trace`: `#F1F5F9` compact logs, metadata blocks, and subtle hover surfaces.
  - `Border-Subtle`: `#E2E8F0` strict 1px dividers.
  - `Text-Primary`: `#0F172A` core content.
  - `Text-Secondary`: `#475569` metadata and supporting labels.
  - `Text-Tertiary`: `#94A3B8` placeholders and weakest text.
  - `Accent-Brand`: `#334155` running/thinking states and primary controls.
  - `Status-Success`: `#166534` completed tasks and successful execution.
  - `Status-Error`: `#991B1B` stderr, failures, and convergence warnings.
- Typography:
  - UI/prose: Inter, Geist, Segoe UI, San Francisco/system sans.
  - Code/data/logs: JetBrains Mono, Fira Code, Geist Mono, ui-monospace.
  - Scale: xs 11px, sm 13px, base 14px, lg 16px.
  - Weights: regular 400 and medium 500 by default; avoid heavy display weights.
- Spacing/layout rhythm: 4px base grid using 4/8/12/16/24px. Favor compact rows and hard separators over large whitespace.
- Shape/radius/elevation: zero elevation by default; use only 1px dividers and small form radii. No box-shadows or card islands in the main workbench; panels are separated by borders only.
- Motion: subtle non-blocking transitions only; smooth auto-scroll for live traces; respect reduced motion.
- Imagery/iconography: minimal monochrome SVG or text icons for folders/images/data; scientific artifacts carry the visual weight.

## Components
- Existing components to reuse:
  - `chat-shell`, `session-sidebar`, `chat-main`, `right-drawer` layout classes.
  - `event-card` SSE card model.
  - `session-list`, `file-list`, `artifact-tree`, `artifact-preview`, `plan-list`, `replay-link` DOM contracts.
  - Existing JavaScript event handling for sessions, files, artifacts, plan, replay, and SSE.
- New/changed components:
  - Light-first scientific dashboard CSS token system.
  - Execution trace accordion/card visual language with a 2px left status rail.
  - Linear-like plan checklist rows with pending/running/completed/failed states.
  - Compact file/artifact tree rows with 12px nested indentation and hover surface.
  - Monospace metadata/log blocks for event details and artifact text previews.
- Variants and states:
  - Event cards: user, assistant/final, retrieval, tool/execution, artifact, error/failure convergence, neutral trace.
  - Plan rows: pending empty box, running blue spinner, completed green check + secondary strikethrough title, failed red indicator.
  - Files/artifacts: empty, hover, previewable, downloadable/openable.
  - Buttons: primary, secondary/preview, disabled/waiting.
- Token/component ownership: `services/fusion_api/app/ui.py` currently owns the static shell tokens; tests in `tests/test_fusion_api_ui.py` lock the contract until a frontend package is extracted.

## Accessibility
- Target standard: WCAG 2.1 AA where practical for the shadow UI.
- Keyboard/focus behavior: visible blue focus rings; preserve form submission; future shortcuts should include Cmd/Ctrl+K command palette and Cmd/Ctrl+/ input focus.
- Contrast/readability: light tokens must maintain high contrast for primary text and semantic states.
- Screen-reader semantics: keep `aria-live` for event stream/preview/replay status; use semantic `aside`, `section`, `header`, `form`, `ol/ul`.
- Reduced motion and sensory considerations: avoid constant large animation; use `prefers-reduced-motion` to disable smooth scrolling/transitions where needed.

## Responsive behavior
- Supported breakpoints/devices: desktop-first, then algorithmic responsive reflow for tablet and mobile. Do not use `transform: scale`; the UI must preserve scientific data integrity by changing layout priority instead of shrinking the whole cockpit.
- Layout system:
  - Use a rigid three-pane flex shell on desktop: 240px left navigation/resources, flex-1 center workspace, and 280–320px operational drawer.
  - Use a fixed dense type scale for dashboard readability: 13px sidebars/lists, 14px base text, and 11px monospace metadata; logs, gene/data identifiers, and status labels must not drop below legible thresholds.
  - Preserve the core analytical workspace before secondary resources when screen width is constrained.
  - Treat the workbench as a fixed-height cockpit app shell, not a long document page: the browser viewport is the application frame, side/resource panels scroll internally, and the composer remains reachable at the bottom of the main analysis workspace.
- Layout adaptations:
  - `>1024px`: three-column structured cockpit: left navigation/resources, center analysis stream/composer, right operational drawer. Column widths are tokenized but intentionally rigid for density (`--nav-w: 240px`, `--drawer-w: 280–320px`).
  - `768px–1024px`: two-column workbench: navigation degrades to an icon-only rail, main workspace remains visible, and the right panel becomes a collapsible operational drawer overlay controlled by an explicit toggle.
  - `<768px`: single-column task mode: first screen prioritizes status, event stream, and composer; resources move below the main workspace; plan/replay/safety remain behind the collapsible operational drawer.
- Touch/hover differences: hover row backgrounds are enhancements only; all file/artifact actions must remain clickable/tappable.

## Interaction states
- Loading: status pill text plus disabled control; no full-screen blocking during agent execution.
- Empty: concise placeholders for sessions, files, artifacts, plan, preview, replay.
- Error: red semantic cards with sanitized messages; failure convergence should include recommendation metadata.
- Success: green plan/execution states and ready status.
- Disabled: lower opacity, wait cursor only on the disabled control.
- Offline/slow network: connection status should shift to “needs attention”; event stream should preserve prior traces.

## Content voice
- Tone: precise, technical, restrained, and explicit.
- Terminology: use “组学助手 / Omics Assistant” for the product and “Biomni A1 / Python runtime” only for the upstream dependency; preserve “Fusion API”, “workspace”, “data lake”, “SSE trace”, “artifact”, “failure convergence”, and “executor boundary” for technical concepts.
- Microcopy rules: prefer status/action nouns over marketing slogans; state boundaries and safety posture plainly.

## Implementation constraints
- Framework/styling system: current Fusion UI is server-served HTML/CSS/JS from FastAPI; avoid new dependencies for this visual pass even though the longer-term extraction target may be React/TypeScript.
- Design-token constraints: CSS custom properties in `FUSION_UI_CSS` are the immediate source for implementation; keep tests synchronized with this file and this `DESIGN.md`.
- Performance constraints: smooth append-only SSE rendering; compact DOM updates; no polling for stream data; avoid layout-heavy visual effects.
- Compatibility constraints: preserve existing DOM IDs/classes used by tests and JavaScript; do not disrupt Gradio or runtime/executor services.
- Test/screenshot expectations: design-token tests, DOM contract tests, browser console smoke, and real Fusion stack smoke should pass before claiming UI work complete.

## Open questions
- [ ] Command palette scope / owner: product+frontend / impact: keyboard workflow and global navigation.
- [ ] Whether to extract a Next.js/React frontend from biomni-lite / owner: architecture / impact: componentization and build pipeline.
- [ ] Artifact preview security policy for HTML/notebook rendering / owner: runtime+security / impact: sandboxing and preview UX.
- [ ] Multi-user auth and tenancy boundaries / owner: platform / impact: session/file visibility and storage model.
