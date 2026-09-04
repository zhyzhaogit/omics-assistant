import { describe, it, expect } from 'vitest';
import { handleArtifactCreated, dedupeArtifactsByPath } from './artifactReducer';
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

describe('dedupeArtifactsByPath', () => {
  it('removes duplicates by path', () => {
    const artifacts: ArtifactRecord[] = [
      { id: 'a1', filename: 'f1.csv', path: 'results/f1.csv', type: 'data', size: '100 B', generatedAt: '' },
      { id: 'a2', filename: 'f1.csv', path: 'results/f1.csv', type: 'data', size: '100 B', generatedAt: '' },
      { id: 'a3', filename: 'f2.png', path: 'results/f2.png', type: 'image', size: '200 B', generatedAt: '' },
    ];
    const result = dedupeArtifactsByPath(artifacts);
    expect(result).toHaveLength(2);
  });
});
