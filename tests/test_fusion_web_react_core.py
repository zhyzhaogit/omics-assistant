from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

FRONTEND = Path("services/fusion_web")


def read(path: str) -> str:
    return (FRONTEND / path).read_text(encoding="utf-8")


def read_store_sources() -> str:
    store_dir = FRONTEND / "src/store"
    files = [
        store_dir / "storeHelpers.ts",
        store_dir / "useOmicsStore.ts",
        *sorted((store_dir / "slices").glob("*.ts")),
    ]
    return "\n".join(p.read_text(encoding="utf-8") for p in files)


def read_inspector_sources() -> str:
    root = FRONTEND / "src/components/workspace"
    files = [root / "TaskInspector.tsx", *sorted((root / "inspector").glob("*.tsx"))]
    return "\n".join(p.read_text(encoding="utf-8") for p in files)


def read_i18n_sources() -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted((FRONTEND / "src/i18n").glob("*.ts")))


def read_ui_sources() -> str:
    paths = [
        "src/App.tsx",
        "src/components/common/BrandLogo.tsx",
        "src/components/common/ToastHost.tsx",
        "src/components/layout/IconRail.tsx",
        "src/components/layout/ProjectSidebar.tsx",
        "src/components/layout/WorkbenchLayout.tsx",
        "src/pages/ProjectHomePage.tsx",
        "src/pages/AllTasksPage.tsx",
        "src/pages/TaskDetailPage.tsx",
        "src/pages/SkillsPage.tsx",
        "src/pages/SettingsPage.tsx",
        "src/components/composer/PromptComposer.tsx",
        "src/components/workspace/TraceAccordion.tsx",
        "src/components/workspace/DockedFileViewer.tsx",
        "src/components/workspace/TaskInspector.tsx",
        "src/components/artifacts/ArtifactPreviewContent.tsx",
        "src/components/markdown/MarkdownRenderer.tsx",
        "src/components/approval/PlanApprovalCard.tsx",
        "src/components/modals/ShareSessionModal.tsx",
        "src/components/modals/ProjectModals.tsx",
        "src/components/modals/SearchCommandModal.tsx",
        "src/components/modals/AllCapabilitiesModal.tsx",
    ]
    return "\n".join(read(path) for path in paths)


def test_fusion_web_declares_react_scientific_dashboard_stack():
    package = json.loads((FRONTEND / "package.json").read_text(encoding="utf-8"))
    vite_config = read("vite.config.ts")

    assert package["scripts"]["build"] == "vite build"
    assert package["scripts"]["typecheck"] == "tsc --noEmit"
    assert "base: '/app/'" in vite_config
    deps = package["dependencies"]
    for dependency in [
        "@vitejs/plugin-react",
        "vite",
        "typescript",
        "react",
        "react-dom",
        "react-router-dom",
        "zustand",
        "clsx",
        "tailwind-merge",
        "react-markdown",
        "remark-gfm",
        "lucide-react",
        "@fontsource/newsreader",
        "@fontsource/inter",
        "@fontsource/jetbrains-mono",
    ]:
        assert dependency in deps or dependency in package.get("devDependencies", {})
    assert "@radix-ui/react-accordion" not in deps


def test_fusion_web_store_models_general_workflow_without_demo_scientific_state():
    store = read_store_sources()

    assert "TaskStatus" in store and "../domain/agentEvents" in store
    assert "export interface ProjectSummary" in store
    assert "export interface PlanStep" in store
    assert "export interface Artifact" in store
    assert (
        "export const useOmicsStore = create<OmicsState>" in store
        or "export const useOmicsStore = create<OmicsStoreState>" in store
    )
    assert "projects:" in store
    assert "activeProjectId" in store
    for demo_value in [
        "fusion-deseq2-demo",
        "GSE223679",
        "01_GSE223679_virome_manhattan.png",
        "execution_trace.ipynb",
        "Reading bulkRNA-seq DESeq2 workflow guide",
        "Offline demo",
    ]:
        assert demo_value not in store


def test_fusion_web_dashboard_implements_required_editorial_workbench_layout_and_sections():
    ui = read_ui_sources()

    assert "h-screen w-full" in ui
    assert "bg-background" in ui
    assert "center-pane" in ui
    assert "right-pane" in ui
    assert "flex-1" in ui
    for key in ["t('projects')", "t('tasks')", "t('inspectorPanelTodo')", "t('inspectorPanelResults')"]:
        assert key in ui
    for retired in [
        "快速任务",
        "我的工作方式",
        "Cancer Multi-omics Agent",
        "Biomni AI Gateway",
        "A1 runtime + Fusion API + executor boundary",
        "Strict science:",
    ]:
        assert retired not in ui
    assert "export function BrandLogo" in ui
    assert "summarizeTaskTitle" in ui
    assert "Plan. Execute. Reproduce." not in ui
    assert "transform: scale" not in ui


def test_fusion_web_uses_required_component_stack_for_chat_traces_and_markdown():
    app = read_ui_sources()

    for token in [
        "ReactMarkdown",
        "remarkGfm",
        "TraceAccordion",
        "DockedFileViewer",
        "TaskInspector",
        "PromptComposer",
        "Send",
        "t('send')",
    ]:
        assert token in app
    assert "font-mono" in app
    assert "event.preventDefault()" in app
    assert "onSubmit={handleSubmit}" in app


def test_fusion_web_right_panel_linear_tasks_and_artifact_actions():
    inspector = read_inspector_sources()

    assert "Loader2" in inspector
    assert "CheckCircle2" in inspector
    assert "Circle" in inspector
    assert "line-through" not in inspector
    assert "t('preview')" in inspector or "previewArtifact" in inspector
    assert "Download" in inspector
    assert "fetchAndDownloadArtifactsZip" in inspector


def test_fusion_web_tailwind_theme_matches_four_theme_hsl_palette():
    config = read("tailwind.config.ts")
    css = read("src/index.css")

    for selector in [
        ".theme-paper.light",
        ".theme-paper.dark",
        ".theme-slate.light",
        ".theme-slate.dark",
        ".oa-box",
        ".oa-seal-badge",
        ".dark .hljs",
    ]:
        assert selector in css
    for token in [
        "--background: 80 16% 97%",
        "--foreground: 185 24% 13%",
        "--sidebar-background:",
        "--rail-background:",
        "--primary: 170 73% 20%",
        "--seal:",
        "--hairline:",
        "--muted-foreground:",
        "--border:",
        "color-scheme: light",
        "color-scheme: dark",
    ]:
        assert token in css or token in config
    assert "radial-gradient" not in css
    assert ".biomni-" not in css


def test_fusion_web_document_scroll_is_locked_at_html_body_and_root():
    css = read("src/index.css")
    marker = "html,\n  body,\n  #root" if "html,\n  body,\n  #root" in css else "html,\nbody,\n#root"
    shell_block = css.split(marker, 1)[1].split("}", 1)[0]

    assert "overflow: hidden" in shell_block


@pytest.mark.skipif(
    shutil.which("npm") is None or not (FRONTEND / "node_modules").is_dir(),
    reason="frontend dependencies are not installed; run npm ci in services/fusion_web",
)
def test_fusion_web_typechecks_and_builds(tmp_path: Path):
    out_dir = tmp_path / "dist"
    for command in (["npm", "run", "typecheck"], ["npm", "run", "build", "--", "--outDir", str(out_dir)]):
        result = subprocess.run(
            command, cwd=FRONTEND, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180
        )
        assert result.returncode == 0, result.stdout
    assert (out_dir / "index.html").is_file()


def test_fusion_web_dependencies_are_ignored_from_git():
    gitignore = Path(".gitignore").read_text(encoding="utf-8")

    assert "services/fusion_web/node_modules/" in gitignore
    assert "services/fusion_web/dist/" in gitignore


def test_fusion_web_step1_router_and_workbench_components_are_extracted():
    package = json.loads((FRONTEND / "package.json").read_text(encoding="utf-8"))
    app = read("src/App.tsx")

    assert "react-router-dom" in package["dependencies"]
    assert "<BrowserRouter>" in app
    assert 'basename="/app"' not in app
    assert "WorkbenchLayout" in app
    assert len(app.splitlines()) < 150
    for route in [
        "/app/projects/:projectId",
        "/app/projects/:projectId/tasks",
        "/app/projects/:projectId/tasks/:taskId",
        "/app/skills",
        "/app/settings",
        "/login",
    ]:
        assert route in app
    for path in [
        "src/components/layout/IconRail.tsx",
        "src/components/layout/ProjectSidebar.tsx",
        "src/components/layout/WorkbenchLayout.tsx",
        "src/components/composer/PromptComposer.tsx",
        "src/components/workspace/TraceAccordion.tsx",
        "src/components/workspace/DockedFileViewer.tsx",
        "src/components/workspace/TaskInspector.tsx",
        "src/components/artifacts/ArtifactPreviewContent.tsx",
        "src/components/common/ToastHost.tsx",
        "src/components/approval/PlanApprovalCard.tsx",
        "src/pages/ProjectHomePage.tsx",
        "src/pages/AllTasksPage.tsx",
        "src/pages/TaskDetailPage.tsx",
        "src/pages/SkillsPage.tsx",
        "src/pages/SettingsPage.tsx",
    ]:
        assert (FRONTEND / path).exists(), path


def test_fusion_web_inspector_uses_clamped_pixel_constraints():
    ui_store = read("src/store/uiStore.ts")
    inspector = read("src/components/workspace/TaskInspector.tsx")

    assert "MIN_INSPECTOR_WIDTH = 255" in ui_store
    assert "MAX_INSPECTOR_WIDTH = 520" in ui_store
    assert "clampInspectorWidth" in ui_store
    assert "clampInspectorWidth" in inspector


def test_fusion_web_workspace_messages_and_home_use_readable_max_widths():
    home = read("src/pages/ProjectHomePage.tsx")
    detail = read("src/pages/TaskDetailPage.tsx")

    assert "max-w-[780px]" in home
    assert "mx-auto" in home
    assert "mx-auto" in detail
    assert "max-w-4xl" not in detail


def test_fusion_web_artifact_preview_opens_in_docked_viewer_not_inline_tree():
    viewer = read("src/components/workspace/DockedFileViewer.tsx")
    inspector = read("src/components/workspace/TaskInspector.tsx")
    detail = read("src/pages/TaskDetailPage.tsx")

    assert "<ArtifactPreviewPanel preview={artifactPreview} expanded />" in viewer
    assert "<DockedFileViewer" in detail
    assert "<ArtifactPreviewPanel" not in inspector
    assert "selectArtifactPreview" not in inspector


def test_fusion_web_removes_redundant_status_and_state_machine_labels():
    app = read("src/App.tsx")
    inspector = read_inspector_sources()
    i18n = read_i18n_sources()

    assert "CurrentStatus" not in app
    assert "ResearchContractCard" not in app
    assert "currentStatusAria" not in i18n
    assert 't("stateMachine")' not in inspector
    assert "stateMachine" not in i18n


def test_fusion_web_uses_shared_dense_markdown_renderer_for_chat_and_artifacts():
    renderer_path = FRONTEND / "src/components/markdown/MarkdownRenderer.tsx"
    assert renderer_path.exists()
    renderer = renderer_path.read_text(encoding="utf-8")
    detail = read("src/pages/TaskDetailPage.tsx")
    preview = read("src/components/artifacts/ArtifactPreviewContent.tsx")
    store = read_store_sources()
    css = read("src/index.css")

    for token in ["ReactMarkdown", "remarkGfm", "components={markdownComponents}", "omics-markdown", "allowElement"]:
        assert token in renderer
    for token in ["table:", "th:", "td:", "code:", "blockquote:", "a:"]:
        assert token in renderer
    assert "rehypeRaw" not in renderer
    assert "dangerouslySetInnerHTML" not in renderer
    assert "MarkdownRenderer" in detail
    assert "ReactMarkdown" not in detail
    assert "remarkGfm" not in detail
    assert 'density="chat"' in detail
    assert "preview.kind === 'markdown'" in preview
    assert 'density="preview"' in preview
    assert "kind: 'empty' | 'table' | 'image' | 'text' | 'markdown' | 'link' | 'json'" in store
    assert "record.kind === 'markdown'" in store
    for selector in [
        ".omics-markdown :where(h1, h2, h3, h4)",
        ".omics-markdown :where(table)",
        ".omics-markdown :where(th, td)",
        ".omics-markdown :where(pre)",
        ".omics-markdown :where(blockquote)",
        ".omics-markdown :where(ul, ol)",
    ]:
        assert selector in css or (
            selector == ".omics-markdown :where(h1, h2, h3, h4)" and ".omics-markdown :where(h1)" in css
        )
