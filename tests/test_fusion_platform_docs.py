from pathlib import Path


def test_fusion_platform_whitepaper_preserves_a1_and_platform_boundaries():
    doc = Path("docs/design/biomni-fusion-platform-whitepaper.md")
    assert doc.exists()
    text = doc.read_text(encoding="utf-8")

    assert "Biomni A1 / Python runtime remains the biomedical agent" in text
    assert "Fusion API is the control plane" in text
    assert "Executor service is the workspace-scoped execution boundary" in text
    assert "Do not replace A1 with a TypeScript agent" in text
    assert "data lake is read-only" in text


def test_fusion_event_contracts_define_status_mapping_and_react_events():
    doc = Path("docs/architecture/fusion-event-contracts.md")
    assert doc.exists()
    text = doc.read_text(encoding="utf-8")

    for token in [
        "TaskStatus = 'pending' | 'in_progress' | 'completed' | 'failed'",
        "running -> in_progress",
        "error -> failed",
        "TodoWritePayload",
        "EnterPlanMode",
        "ExitPlanMode",
        "tool_call_log",
        "execution_stdout",
        "execution_stderr",
        "single ordered event sequencer",
        "artifact watchdog",
    ]:
        assert token in text


def test_shadow_images_enable_a1_token_streaming_for_product_ui():
    runtime = Path("docker/Dockerfile.runtime").read_text(encoding="utf-8")
    fusion_api = Path("docker/Dockerfile.fusion-api").read_text(encoding="utf-8")

    assert "ENV BIOMNI_ENABLE_A1_TOKEN_STREAMING=true" in runtime
    assert "ENV BIOMNI_ENABLE_A1_TOKEN_STREAMING=true" in fusion_api
