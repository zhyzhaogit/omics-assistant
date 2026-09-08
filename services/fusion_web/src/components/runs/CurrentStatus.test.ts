import { describe, it, expect } from 'vitest';
import { latestRun, deriveAgentStatus } from './CurrentStatus';
import type { RunSummary } from '../../store/useBiomniStore';

describe('latestRun', () => {
  it('returns null for empty runs array', () => {
    expect(latestRun([])).toBeNull();
  });

  it('selects the chronologically latest run, not the oldest', () => {
    const runs: RunSummary[] = [
      {
        id: 'run-1-oldest',
        status: 'failed',
        startedAt: '2026-09-08T12:12:16.000Z',
        errorSummary: "[Errno 30] Read-only file system: '/app/data/biomni_data'",
      },
      {
        id: 'run-2-middle',
        status: 'completed',
        startedAt: '2026-09-08T12:18:55.000Z',
      },
      {
        id: 'run-3-latest',
        status: 'completed',
        startedAt: '2026-09-08T12:23:59.000Z',
      },
    ];

    const result = latestRun(runs);
    expect(result).not.toBeNull();
    expect(result?.id).toBe('run-3-latest');
    expect(result?.status).toBe('completed');
  });

  it('handles runs out of order correctly', () => {
    const runs: RunSummary[] = [
      {
        id: 'run-2',
        status: 'completed',
        startedAt: '2026-09-08T13:00:00.000Z',
      },
      {
        id: 'run-1',
        status: 'failed',
        startedAt: '2026-09-08T12:00:00.000Z',
      },
    ];

    expect(latestRun(runs)?.id).toBe('run-2');
  });
});

describe('deriveAgentStatus', () => {
  it('reports completed when latest run is completed even if a prior run failed', () => {
    const latest: RunSummary = {
      id: 'run-3',
      status: 'completed',
      startedAt: '2026-09-08T12:23:59.000Z',
    };

    const status = deriveAgentStatus({
      isStreaming: false,
      statusText: 'Ready',
      errorMessage: null,
      latestRun: latest,
    });

    expect(status.labelKey).toBe('completed');
    expect(status.tone).toContain('text-green-800');
  });

  it('reports live streaming status when isStreaming is true even if latest run was failed', () => {
    const priorFailed: RunSummary = {
      id: 'run-1',
      status: 'failed',
      startedAt: '2026-09-08T12:12:16.000Z',
      errorSummary: 'Some prior error',
    };

    const status = deriveAgentStatus({
      isStreaming: true,
      statusText: 'Streaming',
      errorMessage: null,
      latestRun: priorFailed,
    });

    expect(status.labelKey).toBe('answering');
    expect(status.tone).toContain('text-blue-800');
  });

  it('reports error when latest run actually failed and not streaming', () => {
    const failed: RunSummary = {
      id: 'run-1',
      status: 'failed',
      startedAt: '2026-09-08T12:12:16.000Z',
      errorSummary: 'Fatal execution error',
    };

    const status = deriveAgentStatus({
      isStreaming: false,
      statusText: 'Ready',
      errorMessage: null,
      latestRun: failed,
    });

    expect(status.labelKey).toBe('error');
    expect(status.detail).toBe('Fatal execution error');
  });
});
