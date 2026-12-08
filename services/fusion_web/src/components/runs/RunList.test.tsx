import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { RunList } from "./RunList";
import { useOmicsStore } from "../../store/useOmicsStore";

describe("RunList", () => {
  const originalCancelRun = useOmicsStore.getState().cancelRun;

  beforeEach(() => {
    useOmicsStore.setState({
      locale: "zh",
      activeRunId: "run-2",
      runs: [
        {
          id: "run-1",
          status: "completed",
          rawStatus: "completed",
          startedAt: "2026-12-08T10:00:00Z",
          endedAt: "2026-12-08T10:00:42Z",
          errorSummary: null,
        },
        {
          id: "run-2",
          status: "in_progress",
          rawStatus: "running",
          startedAt: new Date(Date.now() - 5000).toISOString(),
          endedAt: null,
          errorSummary: null,
        },
        {
          id: "run-3",
          status: "failed",
          rawStatus: "failed",
          startedAt: "2026-12-08T10:02:00Z",
          endedAt: "2026-12-08T10:02:03.500Z",
          errorSummary: "KeyError: condition column missing",
        },
      ],
      planSteps: [
        { id: "todo-run-1-1", description: "QC", status: "completed" },
        { id: "todo-run-1-2", description: "DESeq2", status: "completed" },
      ],
      traces: [],
      telemetryByRun: {
        "run-1": {
          runId: "run-1",
          generateCalls: 2,
          inputTokens: 8000,
          outputTokens: 4400,
          totalTokens: 12400,
          executionCount: 3,
          executionFailures: 0,
          selfHealRecovered: false,
          selfHealCount: 0,
        },
      },
    });
  });

  afterEach(() => {
    useOmicsStore.setState({
      cancelRun: originalCancelRun,
      runs: [],
      planSteps: [],
      telemetryByRun: {},
      activeRunId: null,
    });
  });

  it("renders runs with status badges, real elapsed duration, tokens, steps, errors, and per-run cancel", async () => {
    const cancelRun = vi.fn().mockResolvedValue(undefined);
    useOmicsStore.setState({ cancelRun });

    render(<RunList />);

    expect(screen.getByTestId("run-duration-run-1")).toHaveTextContent("42s");
    expect(screen.getByTestId("run-tokens-run-1")).toHaveTextContent("12.4k tok");
    expect(screen.getByTestId("run-row-run-1")).toHaveTextContent("2/2 步");

    expect(screen.getByTestId("run-duration-run-3")).toHaveTextContent("3.5s");
    expect(screen.getByTestId("run-row-run-3")).toHaveTextContent(
      "KeyError: condition column missing",
    );

    // Only the running run has a Cancel button
    expect(screen.queryByTestId("cancel-run-run-1")).not.toBeInTheDocument();
    expect(screen.queryByTestId("cancel-run-run-3")).not.toBeInTheDocument();

    const cancelBtn = screen.getByTestId("cancel-run-run-2");
    await act(async () => {
      fireEvent.click(cancelBtn);
    });
    expect(cancelRun).toHaveBeenCalledWith("run-2");
  });
});
