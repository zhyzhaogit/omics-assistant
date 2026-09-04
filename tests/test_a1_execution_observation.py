from datetime import datetime

from biomni.agent.execution_observation import (
    append_a1_execution_observation,
    build_a1_execution_observation,
)


def test_build_execution_observation_wraps_result_and_records_metadata():
    observation = build_a1_execution_observation(
        result="pi = 3.14",
        triggering_message="<execute>print(pi)</execute>",
        get_captured_plots=lambda: [],
        now=lambda: datetime(2026, 5, 17, 12, 0, 0),
    )

    assert observation.observation_content == "<observation>pi = 3.14</observation>"
    assert observation.execution_entry == {
        "triggering_message": "<execute>print(pi)</execute>",
        "images": [],
        "timestamp": "2026-05-17T12:00:00",
    }


def test_build_execution_observation_copies_captured_plots():
    plots = ["data:image/png;base64,plot1"]

    observation = build_a1_execution_observation(
        result="created plot",
        triggering_message="<execute>plot()</execute>",
        get_captured_plots=lambda: plots,
        now=lambda: datetime(2026, 5, 17, 12, 0, 0),
    )
    plots.append("data:image/png;base64,late-mutation")

    assert observation.execution_entry["images"] == ["data:image/png;base64,plot1"]


def test_build_execution_observation_tolerates_plot_capture_failure():
    warnings = []

    def boom():
        raise RuntimeError("plot backend unavailable")

    observation = build_a1_execution_observation(
        result="ok",
        triggering_message="<execute>print('ok')</execute>",
        get_captured_plots=boom,
        now=lambda: datetime(2026, 5, 17, 12, 0, 0),
        warn=warnings.append,
    )

    assert observation.observation_content == "<observation>ok</observation>"
    assert observation.execution_entry["images"] == []
    assert warnings == ["Warning: Could not capture plots from execution: plot backend unavailable"]


def test_append_execution_observation_preserves_existing_entries_and_returns_content():
    execution_results = [{"triggering_message": "older", "images": [], "timestamp": "older"}]

    content = append_a1_execution_observation(
        execution_results,
        result="new result",
        triggering_message="<execute>print('new')</execute>",
        get_captured_plots=lambda: ["plot-data"],
        now=lambda: datetime(2026, 5, 17, 12, 0, 0),
    )

    assert content == "<observation>new result</observation>"
    assert execution_results == [
        {"triggering_message": "older", "images": [], "timestamp": "older"},
        {
            "triggering_message": "<execute>print('new')</execute>",
            "images": ["plot-data"],
            "timestamp": "2026-05-17T12:00:00",
        },
    ]
