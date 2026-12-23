from pathlib import Path

ROOT = Path("services/fusion_web/src")


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def test_fetch_sse_client_supports_post_stream_chunks_and_named_events():
    source = read("services/sseClient.ts")

    assert "export interface SseMessage" in source
    assert "parseSseChunk" in source
    assert "streamSseResponse" in source
    assert "line.startsWith('event:')" in source
    assert "line.startsWith('data:')" in source
    assert "blocks.pop()" in source
    assert "AbortSignal" in source
    assert "malformed_sse_json" in source


def test_agent_event_router_declares_all_phase_two_event_routes():
    source = read("services/agentEventRouter.ts")

    assert "routeAgentEvent" in source
    for token in [
        "assistant_delta",
        "final_answer",
        "todo_write",
        "enter_plan_mode",
        "exit_plan_mode",
        "tool_call_started",
        "tool_call_log",
        "tool_call_delta",
        "execution_stdout",
        "execution_stderr",
        "artifact_created",
        "failure_converged",
        "done",
        "error",
    ]:
        assert token in source


def test_store_and_client_delegate_sse_parsing_and_event_routing():
    client = "\n".join(
        p.read_text(encoding="utf-8")
        for p in sorted((ROOT / "api").glob("*.ts"))
        if not p.name.endswith(".test.ts") and p.name != "schema.generated.ts"
    )
    store = "\n".join(
        p.read_text(encoding="utf-8")
        for p in [ROOT / "store/useOmicsStore.ts", *sorted((ROOT / "store/slices").glob("*.ts"))]
    )

    assert "streamSseResponse" in client
    assert "parseSseChunk" not in client
    assert "routeAgentEvent" in store
    assert "onAssistantDelta" in store
    assert "onFinalAnswer" in store
    assert "onTrace" in store
