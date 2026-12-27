import { describe, it, expect } from 'vitest';
import { handleArtifactCreated, dedupeArtifactsByPath, getArtifactRunLabels } from './artifactReducer';
import type { ArtifactRecord } from '../../domain/agentEvents';
import type { AgentEvent } from '../../domain/agentEvents';

function makeArtifactEvent(path: string, filename?: string): AgentEvent {
  return {
    type: 'artifact_created',
    content: null,
    metadata: { path, filename: filename ?? path.split('/').pop() ?? path, size_bytes: 100 },
    session_id: 's1',
    run_id: 'r1',
  };
}

describe('handleArtifactCreated', () => {
  it('replaces the visible same-run source version during streaming', () => {
    const first: ArtifactRecord = {
      id: 'first',
      filename: 'analysis.py',
      path: `.artifacts/run-1/${'a'.repeat(64)}/analysis.py`,
      type: 'data',
      size: '100 B',
      generatedAt: '',
      sha256: 'a'.repeat(64),
    };
    const updated = handleArtifactCreated([first], {
      type: 'artifact_created',
      run_id: 'run-1',
      metadata: {
        id: 'latest',
        name: 'analysis.py',
        path: `.artifacts/run-1/${'b'.repeat(64)}/analysis.py`,
        sha256: 'b'.repeat(64),
      },
    });
    expect(updated).toHaveLength(1);
    expect(updated[0].id).toBe('latest');
    expect(updated[0].sha256).toBe('b'.repeat(64));
  });
  it('preserves the server-provided artifact fingerprint during streaming', () => {
    const digest = 'c'.repeat(64);
    const event = makeArtifactEvent('results/markers.csv');
    event.metadata = { ...event.metadata, sha256: digest };
    const result = handleArtifactCreated([], event);
    expect(result[0].sha256).toBe(digest);
  });

  it.each([undefined, null, 42])('does not invent a fingerprint when metadata contains %s', (sha256) => {
    const event = makeArtifactEvent(`.artifacts/run-1/${'a'.repeat(64)}/results/markers.csv`);
    event.metadata = { ...event.metadata, sha256 };
    expect(handleArtifactCreated([], event)[0].sha256).toBeUndefined();
  });
  it('creates an artifact from an event', () => {
    const existing: ArtifactRecord[] = [];
    const result = handleArtifactCreated(existing, makeArtifactEvent('results/markers.csv'));
    expect(result).toHaveLength(1);
    expect(result[0].filename).toBe('results/markers.csv');
    expect(result[0].path).toBe('results/markers.csv');
  });

  it('does not duplicate artifacts with the same path', () => {
    const existing: ArtifactRecord[] = [];
    const first = handleArtifactCreated(existing, makeArtifactEvent('results/markers.csv'));
    const second = handleArtifactCreated(first, makeArtifactEvent('results/markers.csv'));
    expect(second).toHaveLength(1);
  });

  it('adds multiple different artifacts', () => {
    const existing: ArtifactRecord[] = [];
    const step1 = handleArtifactCreated(existing, makeArtifactEvent('results/markers.csv'));
    const step2 = handleArtifactCreated(step1, makeArtifactEvent('results/umap.png'));
    expect(step2).toHaveLength(2);
  });
});

describe('getArtifactRunLabels', () => {
  it('requires distinct snapshot runs and never assigns a run to an ordinary or malformed path', () => {
    const base: ArtifactRecord = {
      id: 'first',
      filename: 'inventory.csv',
      type: 'data',
      size: '100 B',
      generatedAt: '',
    };
    const digest = 'a'.repeat(64);
    const artifacts = [
      { ...base, path: `.artifacts/run-11111111/${digest}/a/inventory.csv` },
      { ...base, id: 'second', path: `.artifacts/run-11111111/${digest}/b/inventory.csv` },
      { ...base, id: 'plain', path: 'inventory.csv' },
      { ...base, id: 'unknown', path: '.artifacts/run-22222222/invalid/inventory.csv' },
      { ...base, id: 'other', filename: 'other.csv', path: `.artifacts/run-22222222/${digest}/other.csv` },
    ];
    expect(getArtifactRunLabels(artifacts).size).toBe(0);
    const labels = getArtifactRunLabels([
      ...artifacts,
      { ...base, id: 'third', path: `.artifacts/run-22222222/${digest}/a/inventory.csv` },
    ]);
    expect([...labels.keys()]).toEqual(['first', 'second', 'third']);
    expect(labels.get('second')?.title).toBe('b/inventory.csv #11111111');
    expect(labels.get('third')?.tag).toBe('#22222222');
  });
});

describe('dedupeArtifactsByPath', () => {
  it('shows only the latest snapshot for the same run and source path', () => {
    const firstDigest = 'a'.repeat(64);
    const latestDigest = 'b'.repeat(64);
    const artifacts: ArtifactRecord[] = [
      {
        id: 'first',
        filename: 'run_paired_deseq.py',
        path: `.artifacts/run-1/${firstDigest}/scripts/run_paired_deseq.py`,
        type: 'data',
        size: '100 B',
        generatedAt: '',
      },
      {
        id: 'latest',
        filename: 'run_paired_deseq.py',
        path: `.artifacts/run-1/${latestDigest}/scripts/run_paired_deseq.py`,
        type: 'data',
        size: '120 B',
        generatedAt: '',
      },
    ];

    const result = dedupeArtifactsByPath(artifacts);

    expect(result).toEqual([artifacts[1]]);
  });

  it('preserves snapshots from different runs for the same source path', () => {
    const digest = 'a'.repeat(64);
    const artifacts: ArtifactRecord[] = [
      {
        id: 'run-1',
        filename: 'run_paired_deseq.py',
        path: `.artifacts/run-1/${digest}/scripts/run_paired_deseq.py`,
        type: 'data',
        size: '100 B',
        generatedAt: '',
      },
      {
        id: 'run-2',
        filename: 'run_paired_deseq.py',
        path: `.artifacts/run-2/${digest}/scripts/run_paired_deseq.py`,
        type: 'data',
        size: '100 B',
        generatedAt: '',
      },
    ];

    expect(dedupeArtifactsByPath(artifacts)).toEqual(artifacts);
  });

  it('preserves the same filename from different source paths', () => {
    const digest = 'a'.repeat(64);
    const artifacts: ArtifactRecord[] = [
      {
        id: 'scripts',
        filename: 'run_paired_deseq.py',
        path: `.artifacts/run-1/${digest}/scripts/run_paired_deseq.py`,
        type: 'data',
        size: '100 B',
        generatedAt: '',
      },
      {
        id: 'archive',
        filename: 'run_paired_deseq.py',
        path: `.artifacts/run-1/${digest}/archive/run_paired_deseq.py`,
        type: 'data',
        size: '100 B',
        generatedAt: '',
      },
    ];

    expect(dedupeArtifactsByPath(artifacts)).toEqual(artifacts);
  });

  it('keeps ordinary path deduplication unchanged', () => {
    const artifacts: ArtifactRecord[] = [
      { id: 'first', filename: 'f1.csv', path: 'results/f1.csv', type: 'data', size: '100 B', generatedAt: '' },
      { id: 'latest', filename: 'f1.csv', path: 'results/f1.csv', type: 'data', size: '120 B', generatedAt: '' },
      { id: 'other', filename: 'f2.png', path: 'results/f2.png', type: 'image', size: '200 B', generatedAt: '' },
    ];

    expect(dedupeArtifactsByPath(artifacts)).toEqual([artifacts[1], artifacts[2]]);
  });
});
