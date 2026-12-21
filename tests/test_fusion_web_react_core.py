from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

FRONTEND = Path("services/fusion_web")


def read(path: str) -> str:
    return (FRONTEND / path).read_text()


def read_store_sources() -> str:
    return "\n".join(
        read(p)
        for p in (
            "src/store/storeHelpers.ts",
            "src/store/useOmicsStore.ts",
            "src/store/slices/artifactSlice.ts",
            "src/store/slices/planSlice.ts",
        )
    )


def read_ui_sources() -> str:
    paths = [
        "src/App.tsx",
        "src/components/layout/AppShell.tsx",
        "src/components/sidebar/LeftNavigation.tsx",
        "src/components/markdown/MarkdownRenderer.tsx",
        "src/components/workspace/WorkspaceHeader.tsx",
        "src/components/workspace/ChatStream.tsx",
        "src/components/workspace/InputConsole.tsx",
        "src/components/workspace/UnifiedWorkspacePane.tsx",
        "src/components/traces/TracePanel.tsx",
        "src/components/plan/PlanList.tsx",
        "src/components/artifacts/ArtifactTree.tsx",
        "src/components/approval/PlanApprovalCard.tsx",
    ]
    return "\n".join(read(path) for path in paths)


def test_fusion_web_declares_react_scientific_dashboard_stack():
    package = json.loads((FRONTEND / "package.json").read_text())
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
        "zustand",
        "react-markdown",
        "remark-gfm",
        "lucide-react",
        "@radix-ui/react-accordion",
    ]:
        assert dependency in deps or dependency in package.get("devDependencies", {})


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


def test_fusion_web_dashboard_implements_required_three_pane_layout_and_sections():
    ui = read_ui_sources()

    assert "h-screen w-full flex" in ui
    assert "bg-[#F8F7F4]" in ui
    assert "left-pane" in ui
    assert "center-pane" in ui
    assert "right-pane" in ui
    assert "flex-1" in ui
    for key in ['t("projects")', 't("tasks")', 't("todo")', 't("results")']:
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
    assert "function OmicsAssistantLogo" in ui
    assert "deriveWorkspaceTitle" in ui
    assert "Plan. Execute. Reproduce." not in ui
    assert "transform: scale" not in ui


def test_fusion_web_uses_required_component_stack_for_chat_traces_and_markdown():
    app = read_ui_sources()

    for token in [
        "ReactMarkdown",
        "remarkGfm",
        "Accordion",
        "AccordionItem",
        "AccordionTrigger",
        "AccordionContent",
        "ScrollArea",
        "Button",
        "Separator",
        "Paperclip",
        "Send",
        't("send")',
    ]:
        assert token in app
    assert "font-mono" in app
    assert "border-l-2" in app
    assert "bg-slate-100" in app
    assert "event.preventDefault()" in app
    assert "onSubmit={handleSubmit}" in app


def test_fusion_web_right_panel_linear_tasks_and_artifact_actions():
    app = read_ui_sources()
    plan_list = read("src/components/plan/PlanList.tsx")

    assert "Loader2" in app
    assert "CheckCircle2" in app
    assert "Circle" in app
    assert "line-through" not in plan_list
    assert "text-slate-400" in plan_list
    assert 't("preview")' in app
    assert 't("download")' in app
    assert "Eye" in app
    assert "DownloadIcon" in app


def test_fusion_web_tailwind_theme_matches_light_professional_palette():
    config = read("tailwind.config.ts")
    css = read("src/index.css")

    for color in [
        "#F8FAFC",
        "#FFFFFF",
        "#F1F5F9",
        "#E2E8F0",
        "#0F172A",
        "#475569",
        "#94A3B8",
        "#334155",
        "#166534",
        "#991B1B",
    ]:
        assert color in config or color in css
    assert "box-shadow" not in css
    assert "radial-gradient" not in css


def test_fusion_web_document_scroll_is_locked_at_html_body_and_root():
    css = read("src/index.css")
    shell_block = css.split("html,\nbody,\n#root", 1)[1].split("}", 1)[0]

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
    gitignore = Path(".gitignore").read_text()

    assert "services/fusion_web/node_modules/" in gitignore
    assert "services/fusion_web/dist/" in gitignore


def test_fusion_web_phase3_appshell_and_presenter_components_are_extracted():
    package = json.loads((FRONTEND / "package.json").read_text())
    app = read("src/App.tsx")
    shell = read("src/components/layout/AppShell.tsx")

    assert "react-resizable-panels" in package["dependencies"]
    for token in ["PanelGroup", "Panel", "PanelResizeHandle"]:
        assert token in shell
    assert 'data-direction="horizontal"' in shell or 'orientation="horizontal"' in shell
    assert "left-pane" in shell
    assert "center-pane" in shell
    assert "right-pane" in shell
    assert "resize-handle" in shell
    assert "AppShell" in app
    assert len(app.splitlines()) < 520
    for path in [
        "src/components/sidebar/LeftNavigation.tsx",
        "src/components/workspace/ChatStream.tsx",
        "src/components/workspace/InputConsole.tsx",
        "src/components/traces/TracePanel.tsx",
        "src/components/plan/PlanList.tsx",
        "src/components/artifacts/ArtifactTree.tsx",
        "src/components/approval/PlanApprovalCard.tsx",
    ]:
        assert (FRONTEND / path).exists(), path


def test_fusion_web_resizable_shell_uses_pixel_panel_constraints_not_overflow_min_widths():
    shell = read("src/components/layout/AppShell.tsx")

    assert 'defaultSize="240px"' in shell
    assert 'minSize="204px"' in shell
    assert 'maxSize="320px"' in shell
    assert '"340px"' in shell
    assert '"280px"' in shell
    assert '"460px"' in shell
    assert 'groupResizeBehavior="preserve-pixel-size"' in shell
    assert "min-w-[216px]" not in shell
    assert "min-w-[280px]" not in shell


def test_fusion_web_workspace_messages_and_traces_use_readable_max_widths():
    chat = read("src/components/workspace/ChatStream.tsx")

    assert 'max-w-[960px]' in chat
    assert 'max-w-[1000px]' in chat
    assert 'max-w-[1200px]' in chat
    assert 'mx-auto' in chat
    assert 'max-w-4xl' not in chat


def test_fusion_web_artifact_preview_opens_in_resizable_side_pane_not_inline_tree():
    shell = read("src/components/layout/AppShell.tsx")
    app = read("src/App.tsx")
    unified_right = read("src/components/workspace/UnifiedWorkspacePane.tsx")
    tree = read("src/components/artifacts/ArtifactTree.tsx")

    assert 'id="preview-pane"' not in shell
    assert "previewActive?: boolean" in shell
    assert "previewActive={isPreviewOpen}" in app
    assert "<UnifiedWorkspacePane />" in app
    assert "<ArtifactPreviewPane embedded />" in unified_right
    tree_body = tree.split("export function ArtifactTree", 1)[1]
    assert "ArtifactPreviewPanel" not in tree_body
    assert "selectArtifactPreview" not in tree_body


def test_fusion_web_removes_redundant_status_and_state_machine_labels():
    app = read("src/App.tsx")
    plan = read("src/components/plan/PlanList.tsx")
    i18n = read("src/i18n.ts")

    assert "CurrentStatus" not in app
    assert "ResearchContractCard" not in app
    assert "currentStatusAria" not in i18n
    assert 't("stateMachine")' not in plan
    assert "stateMachine" not in i18n


def test_fusion_web_uses_shared_dense_markdown_renderer_for_chat_and_artifacts():
    renderer_path = FRONTEND / "src/components/markdown/MarkdownRenderer.tsx"
    assert renderer_path.exists()
    renderer = renderer_path.read_text(encoding="utf-8")
    chat = read("src/components/workspace/ChatStream.tsx")
    artifacts = read("src/components/artifacts/ArtifactTree.tsx")
    store = read_store_sources()
    css = read("src/index.css")

    for token in ["ReactMarkdown", "remarkGfm", "components={markdownComponents}", "omics-markdown", "allowElement"]:
        assert token in renderer
    for token in ["table:", "th:", "td:", "code:", "blockquote:", "a:"]:
        assert token in renderer
    assert "rehypeRaw" not in renderer
    assert "dangerouslySetInnerHTML" not in renderer
    assert "MarkdownRenderer" in chat
    assert "ReactMarkdown" not in chat
    assert "remarkGfm" not in chat
    assert 'density="chat"' in chat
    assert 'preview.kind === "markdown"' in artifacts
    assert 'density="preview"' in artifacts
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
        assert selector in css
