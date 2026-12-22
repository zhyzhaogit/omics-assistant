from pathlib import Path

import pytest
from biomni.agent.runtime_adapter import BiomniRuntimeAdapter


class FakeA1Artifact:
    def go_stream(self, prompt):
        yield {"output": "Saved figure to artifacts/plot.png"}
        yield {"output": "Wrote results to results.csv"}
        yield {"output": "<solution>Generated files.</solution>"}


def test_adapter_emits_artifact_events_for_paths_inside_workspace(tmp_path):
    artifacts_dir = tmp_path / "artifacts"
    artifacts_dir.mkdir()
    plot = artifacts_dir / "plot.png"
    plot.write_bytes(b"fake-png")
    csv = tmp_path / "results.csv"
    csv.write_text("gene,value\nBRCA1,1\n")

    adapter = BiomniRuntimeAdapter(
        a1_factory=FakeA1Artifact,
        session_id="sess-1",
        run_id="run-1",
        workspace_path=str(tmp_path),
    )

    events = list(adapter.stream_message("make files"))
    artifact_events = [event for event in events if event.type == "artifact_created"]

    assert [event.metadata["name"] for event in artifact_events] == ["plot.png", "results.csv"]
    assert artifact_events[0].metadata["path"] == "artifacts/plot.png"
    assert artifact_events[0].metadata["mime_type"] == "image/png"
    assert artifact_events[0].metadata["size_bytes"] == len(b"fake-png")
    assert artifact_events[1].metadata["path"] == "results.csv"
    assert artifact_events[1].metadata["mime_type"] == "text/csv"


def test_adapter_never_reports_uploaded_inputs_as_generated_artifacts(tmp_path):
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    source = uploads / "matrix.csv"
    source.write_text("feature,s1\nf1,1\n")

    class FakeA1ReadsUpload:
        def go_stream(self, prompt):
            yield {"output": "Read uploads/matrix.csv"}
            yield {"output": "<solution>Checked uploads/matrix.csv.</solution>"}

    adapter = BiomniRuntimeAdapter(
        a1_factory=FakeA1ReadsUpload,
        session_id="sess-1",
        run_id="run-1",
        workspace_path=str(tmp_path),
    )

    events = list(adapter.stream_message("inspect matrix", files=["uploads/matrix.csv"]))

    assert [event for event in events if event.type == "artifact_created"] == []


def test_adapter_does_not_emit_artifact_for_path_outside_workspace(tmp_path):
    outside = Path("/tmp/outside-biomni-artifact.txt")
    outside.write_text("secret")

    class FakeA1Outside:
        def go_stream(self, prompt):
            yield {"output": f"Saved to {outside}"}
            yield {"output": "<solution>done</solution>"}

    adapter = BiomniRuntimeAdapter(
        a1_factory=FakeA1Outside,
        session_id="sess-1",
        workspace_path=str(tmp_path),
    )

    events = list(adapter.stream_message("try outside"))

    assert [event.type for event in events] == ["trace", "trace", "assistant_delta", "trace", "final_answer", "done"]
    assert events[0].metadata["phase"] == "runtime_started"
    assert events[1].metadata["phase"] == "model_thinking"
    assert events[3].metadata["phase"] == "no_tool_needed"


def test_adapter_discovers_new_workspace_files_as_artifacts_even_without_path_text(tmp_path):
    existing = tmp_path / "existing.csv"
    existing.write_text("old")

    class FakeA1WritesFile:
        def go_stream(self, prompt):
            (tmp_path / "results").mkdir()
            (tmp_path / "results/markers.csv").write_text("gene,score\nA,1\n")
            yield {"output": "Analysis completed."}
            yield {"output": "<solution>Generated marker table.</solution>"}

    adapter = BiomniRuntimeAdapter(
        a1_factory=FakeA1WritesFile,
        session_id="sess-1",
        run_id="run-1",
        workspace_path=str(tmp_path),
    )

    events = list(adapter.stream_message("make marker table"))
    artifact_events = [event for event in events if event.type == "artifact_created"]

    assert [event.metadata["path"] for event in artifact_events] == ["results/markers.csv"]
    assert artifact_events[0].metadata["name"] == "markers.csv"
    assert artifact_events[0].metadata["mime_type"] == "text/csv"
    assert artifact_events[0].metadata["size_bytes"] == len("gene,score\nA,1\n")


def test_adapter_does_not_duplicate_explicit_artifact_during_workspace_discovery(tmp_path):
    class FakeA1WritesAndReportsFile:
        def go_stream(self, prompt):
            (tmp_path / "plot.png").write_bytes(b"png")
            yield {"output": "Saved figure to plot.png"}
            yield {"output": "<solution>Generated plot.</solution>"}

    adapter = BiomniRuntimeAdapter(
        a1_factory=FakeA1WritesAndReportsFile,
        session_id="sess-1",
        run_id="run-1",
        workspace_path=str(tmp_path),
    )

    events = list(adapter.stream_message("make plot"))
    artifact_events = [event for event in events if event.type == "artifact_created"]

    assert [event.metadata["path"] for event in artifact_events] == ["plot.png"]


def test_adapter_emits_artifact_when_final_answer_mentions_existing_workspace_path(tmp_path):
    results = tmp_path / "results"
    results.mkdir()
    markers = results / "markers.csv"
    markers.write_text("gene,score\nA,1\n")

    class FakeA1MentionsPath:
        def go_stream(self, prompt):
            yield {"output": "<solution>results/markers.csv</solution>"}

    adapter = BiomniRuntimeAdapter(
        a1_factory=FakeA1MentionsPath,
        session_id="sess-1",
        run_id="run-1",
        workspace_path=str(tmp_path),
    )

    events = list(adapter.stream_message("where is the marker table?"))
    artifact_events = [event for event in events if event.type == "artifact_created"]

    assert [event.metadata["path"] for event in artifact_events] == ["results/markers.csv"]


def test_adapter_does_not_duplicate_solution_artifact_during_workspace_discovery(tmp_path):
    class FakeA1WritesAndMentionsFileInFinalAnswer:
        def go_stream(self, prompt):
            (tmp_path / "results").mkdir()
            (tmp_path / "results/markers.csv").write_text("gene,score\nBRCA1,0.98\n")
            yield {"output": "<solution>Generated /app/workspace/results/markers.csv</solution>"}

    adapter = BiomniRuntimeAdapter(
        a1_factory=FakeA1WritesAndMentionsFileInFinalAnswer,
        session_id="sess-1",
        run_id="run-1",
        workspace_path=str(tmp_path),
    )

    events = list(adapter.stream_message("make marker table"))
    artifact_events = [event for event in events if event.type == "artifact_created"]

    assert [event.metadata["path"] for event in artifact_events] == ["results/markers.csv"]


def test_adapter_discovers_new_workspace_artifacts_even_when_runtime_errors(tmp_path):
    class FakeA1WritesThenFails:
        def go_stream(self, prompt):
            (tmp_path / "partial.csv").write_text("gene,score\nTP53,2\n")
            raise RuntimeError("analysis failed after partial output")

    adapter = BiomniRuntimeAdapter(
        a1_factory=FakeA1WritesThenFails,
        session_id="sess-1",
        run_id="run-1",
        workspace_path=str(tmp_path),
    )

    events = list(adapter.stream_message("make partial result"))
    artifact_events = [event for event in events if event.type == "artifact_created"]

    assert [event.metadata["path"] for event in artifact_events] == ["partial.csv"]
    assert events[-1].type == "done"
    assert events[-1].metadata["ok"] is False


def test_adapter_discovers_changed_workspace_artifacts_with_existing_paths(tmp_path):
    existing = tmp_path / "results.csv"
    existing.write_text("gene,score\nTP53,1\n")

    class FakeA1UpdatesExistingFile:
        def go_stream(self, prompt):
            existing.write_text("gene,score\nTP53,3\n")
            yield {"output": "<solution>Updated results.csv</solution>"}

    adapter = BiomniRuntimeAdapter(
        a1_factory=FakeA1UpdatesExistingFile,
        session_id="sess-1",
        run_id="run-1",
        workspace_path=str(tmp_path),
    )

    events = list(adapter.stream_message("update result table"))
    artifact_events = [event for event in events if event.type == "artifact_created"]

    assert [event.metadata["path"] for event in artifact_events] == ["results.csv"]
    assert artifact_events[0].metadata["size_bytes"] == len("gene,score\nTP53,3\n")


def test_adapter_does_not_discover_symlink_artifact_outside_workspace(tmp_path):
    outside = tmp_path.parent / "outside-secret.csv"
    outside.write_text("token,secret\napi_key,should-not-leak\n")

    class FakeA1CreatesSymlink:
        def go_stream(self, prompt):
            (tmp_path / "leaked.csv").symlink_to(outside)
            yield {"output": "<solution>Created leaked.csv</solution>"}

    adapter = BiomniRuntimeAdapter(
        a1_factory=FakeA1CreatesSymlink,
        session_id="sess-1",
        run_id="run-1",
        workspace_path=str(tmp_path),
    )

    events = list(adapter.stream_message("make symlink"))
    artifact_events = [event for event in events if event.type == "artifact_created"]

    assert artifact_events == []


def test_adapter_does_not_emit_explicit_internal_artifact_snapshot(tmp_path):
    snapshot = tmp_path / ".artifacts" / "run-1" / "digest" / "results" / "result.txt"
    snapshot.parent.mkdir(parents=True)
    snapshot.write_text("ok")

    class FakeA1MentionsInternalSnapshot:
        def go_stream(self, prompt):
            yield {"output": "Saved an internal snapshot."}
            yield {"output": "<solution>Done.</solution>"}

    class AdapterExtractsInternalSnapshot(BiomniRuntimeAdapter):
        def _extract_artifact_candidate(self, text):
            if text == "Saved an internal snapshot.":
                return str(snapshot)
            return super()._extract_artifact_candidate(text)

    adapter = AdapterExtractsInternalSnapshot(
        a1_factory=FakeA1MentionsInternalSnapshot,
        session_id="sess-1",
        run_id="run-1",
        workspace_path=str(tmp_path),
    )

    events = list(adapter.stream_message("report result"))

    assert [event for event in events if event.type == "artifact_created"] == []


def test_adapter_does_not_rediscover_internal_snapshot_created_while_streaming(tmp_path):
    class FakeA1WritesResultThenSnapshotAppears:
        def go_stream(self, prompt):
            result = tmp_path / "results" / "result.txt"
            result.parent.mkdir()
            result.write_text("ok")
            yield {"output": "Saved result to results/result.txt"}
            snapshot = tmp_path / ".artifacts" / "run-1" / "digest" / "results" / "result.txt"
            snapshot.parent.mkdir(parents=True)
            snapshot.write_text("ok")
            yield {"output": "<solution>Done.</solution>"}

    adapter = BiomniRuntimeAdapter(
        a1_factory=FakeA1WritesResultThenSnapshotAppears,
        session_id="sess-1",
        run_id="run-1",
        workspace_path=str(tmp_path),
    )

    events = list(adapter.stream_message("make result"))
    artifact_paths = [event.metadata["path"] for event in events if event.type == "artifact_created"]

    assert artifact_paths == ["results/result.txt"]


def test_adapter_workspace_inventory_hides_internal_artifact_snapshots(tmp_path):
    upload = tmp_path / "uploads" / "matrix.csv"
    upload.parent.mkdir()
    upload.write_text("gene,s1\nA,1\n")
    result = tmp_path / "results" / "summary.csv"
    result.parent.mkdir()
    result.write_text("gene,value\nA,1\n")
    snapshot = tmp_path / ".artifacts" / "digest.csv"
    snapshot.parent.mkdir(parents=True)
    snapshot.write_text("gene,value\nA,1\n")

    adapter = BiomniRuntimeAdapter(
        a1_factory=FakeA1Artifact,
        session_id="sess-1",
        run_id="run-1",
        workspace_path=str(tmp_path),
    )

    assert adapter._session_workspace_inventory() == ["results/summary.csv", "uploads/matrix.csv"]


@pytest.mark.parametrize("candidate", [".scratch/check.csv", "check-link.csv", ".scratch/result-link.csv"])
def test_adapter_does_not_map_scratch_artifacts_or_symlink_aliases(tmp_path, candidate, monkeypatch):
    scratch = tmp_path / ".scratch"
    scratch.mkdir()
    (scratch / "check.csv").write_text("temporary")
    (tmp_path / "result.csv").write_text("deliverable")
    (tmp_path / "check-link.csv").symlink_to(scratch / "check.csv")
    (scratch / "result-link.csv").symlink_to(tmp_path / "result.csv")
    adapter = BiomniRuntimeAdapter(a1_factory=FakeA1Artifact, session_id="sess-1", workspace_path=str(tmp_path))
    monkeypatch.setattr(adapter, "_extract_artifact_candidate", lambda text: str(tmp_path / candidate))

    assert adapter._map_artifact_output("Saved check") is None


def test_adapter_discovery_and_inventory_hide_only_internal_scratch(tmp_path):
    adapter = BiomniRuntimeAdapter(a1_factory=FakeA1Artifact, session_id="sess-1", workspace_path=str(tmp_path))
    before = adapter._workspace_file_snapshot()
    for relative in [
        ".scratch/check.csv",
        "results/.scratch/legitimate.csv",
        "results/.notes.txt",
        "uploads/input.csv",
        ".hidden/ok.csv",
        "_repro_check/ok.csv",
        ".scratchpad/ok.csv",
    ]:
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(relative)
    (tmp_path / "check-link.csv").symlink_to(tmp_path / ".scratch/check.csv")
    (tmp_path / ".scratch/result-link.csv").symlink_to(tmp_path / "results/.notes.txt")

    assert [event.metadata["path"] for event in adapter._discover_workspace_artifacts(before, set())] == [
        ".hidden/ok.csv",
        ".scratchpad/ok.csv",
        "_repro_check/ok.csv",
        "results/.notes.txt",
        "results/.scratch/legitimate.csv",
    ]
    assert adapter._session_workspace_inventory(max_depth=4) == [
        ".hidden/ok.csv",
        ".scratchpad/ok.csv",
        "_repro_check/ok.csv",
        "results/.notes.txt",
        "results/.scratch/legitimate.csv",
        "uploads/input.csv",
    ]
