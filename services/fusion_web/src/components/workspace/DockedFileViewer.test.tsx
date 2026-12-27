import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { DockedFileViewer } from './DockedFileViewer';
import { useOmicsStore } from '../../store/useOmicsStore';
import { useUiStore } from '../../store/uiStore';
import type { TraceAccordionRecord } from './TraceAccordion';

describe('DockedFileViewer', () => {
  const originalAddAnchor = useOmicsStore.getState().addArtifactAnchor;
  const originalFocusStep = useOmicsStore.getState().focusStepForArtifact;
  const originalPreviewArtifact = useOmicsStore.getState().previewArtifact;

  beforeEach(() => {
    useUiStore.setState({
      dockedTabs: [],
      activeDockedTabId: null,
      toasts: [],
    });
    useOmicsStore.setState({
      locale: 'zh',
      activeSessionId: 'sess-1',
      artifacts: [
        {
          id: 'art-1',
          filename: 'summary.txt',
          path: 'results/summary.txt',
          size: '12 B',
          type: 'data',
          generatedAt: '10:00',
          sha256: 'a'.repeat(64),
        },
      ],
      cloudFiles: [],
      artifactPreview: {
        kind: 'text',
        artifactId: 'art-1',
        name: 'summary.txt',
        content: 'Artifact summary body',
      },
      latestStopProof: {
        runId: 'run-stop',
        cancelledBy: 'user-1',
        accepted: true,
        terminated: true,
        namespaceReset: true,
        timestamp: '2026-12-21T10:00:00Z',
      },
      scientificReport: null,
      isLoadingScientificReport: false,
      addArtifactAnchor: vi.fn(),
      focusStepForArtifact: vi.fn().mockReturnValue('step-1'),
      previewArtifact: vi.fn().mockResolvedValue(undefined),
    });
  });

  afterEach(() => {
    useOmicsStore.setState({
      addArtifactAnchor: originalAddAnchor,
      focusStepForArtifact: originalFocusStep,
      previewArtifact: originalPreviewArtifact,
    });
  });

  it('distinguishes matching tabs even after closing one and anchors the active archive path', async () => {
    const user = userEvent.setup();
    const artifacts = ['run-11111111', 'run-22222222'].map((runId) => ({
      ...useOmicsStore.getState().artifacts[0],
      id: `artifact-${runId}`,
      filename: 'inventory.csv',
      path: `.artifacts/${runId}/${'a'.repeat(64)}/results/inventory.csv`,
    }));
    useOmicsStore.setState({ artifacts, artifactPreview: { kind: 'empty' } });
    for (const artifact of artifacts) {
      useUiStore.getState().openDockedTab({
        id: `artifact:${artifact.id}`,
        kind: 'artifact',
        artifactId: artifact.id,
        sessionId: 'sess-1',
        title: artifact.filename,
        path: artifact.path,
      });
    }
    render(<DockedFileViewer />);
    const firstTab = screen.getByRole('tab', { name: 'inventory.csv #11111111' });
    expect(firstTab).toHaveTextContent('#11111111');
    expect(firstTab).toHaveAttribute('title', 'results/inventory.csv #11111111');
    expect(screen.getByRole('tab', { name: 'inventory.csv #22222222', selected: true })).toHaveTextContent('#22222222');
    await user.click(firstTab);
    await user.click(screen.getByRole('button', { name: '关闭标签 inventory.csv #22222222' }));
    expect(screen.getByRole('tab', { selected: true })).toHaveTextContent('#11111111');
    await user.click(screen.getByTestId('viewer-ask-about-button'));
    expect(useOmicsStore.getState().addArtifactAnchor).toHaveBeenCalledWith(
      expect.objectContaining({ id: artifacts[0].id, name: 'inventory.csv', path: artifacts[0].path }),
    );
  });

  it('switches between artifact and code trace tabs, keeping STDERR and STDOUT separate', async () => {
    const user = userEvent.setup();
    const addAnchorMock = vi.fn();
    const focusStepMock = vi.fn().mockReturnValue('step-1');
    useOmicsStore.setState({
      addArtifactAnchor: addAnchorMock,
      focusStepForArtifact: focusStepMock,
    });

    const trace: TraceAccordionRecord = {
      id: 'trace-1',
      runId: 'run-stop',
      title: 'Run Python script',
      status: 'completed',
      language: 'python',
      code: 'print("ok")',
      stdout: 'ALL GOOD',
      stderr: 'minor warning',
      duration: '1.2s',
      details: 'ok',
      stopProof: {
        runId: 'run-stop',
        cancelledBy: 'user-1',
        accepted: true,
        terminated: true,
        namespaceReset: true,
        timestamp: '2026-12-21T10:00:00Z',
      },
    };

    useUiStore.setState({
      dockedTabs: [
        {
          id: 'artifact:art-1',
          kind: 'artifact',
          artifactId: 'art-1',
          title: 'summary.txt',
          path: 'results/summary.txt',
        },
        {
          id: 'trace:trace-1',
          kind: 'trace',
          traceId: 'trace-1',
          title: 'Run Python script',
        },
      ],
      activeDockedTabId: 'artifact:art-1',
    });

    render(<DockedFileViewer traces={[trace]} />);

    expect(screen.getByTestId('docked-file-viewer')).toBeInTheDocument();
    expect(await screen.findByText('Artifact summary body', {}, { timeout: 5000 })).toBeInTheDocument();

    await user.click(screen.getByTestId('viewer-ask-about-button'));
    expect(addAnchorMock).toHaveBeenCalledWith(expect.objectContaining({ id: 'art-1', name: 'summary.txt' }));

    await user.click(screen.getByTestId('viewer-locate-step-button'));
    expect(focusStepMock).toHaveBeenCalledOnce();

    // Switch to trace tab
    await user.click(screen.getByText('Run Python script'));
    expect(useUiStore.getState().activeDockedTabId).toBe('trace:trace-1');
    expect(screen.getByTestId('viewer-trace-stdout')).toHaveTextContent('ALL GOOD');
    expect(screen.getByTestId('viewer-trace-stderr')).toHaveTextContent('minor warning');
    expect(screen.getByTestId('viewer-stop-proof')).toBeInTheDocument();

    // Close active tab falls back to artifact tab
    const closeBtns = screen.getAllByRole('button', { name: /关闭/ });
    await user.click(closeBtns[1]);
    expect(useUiStore.getState().activeDockedTabId).toBe('artifact:art-1');
  });
});
