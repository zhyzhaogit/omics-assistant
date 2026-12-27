import type { AgentEvent, ArtifactRecord } from '../../domain/agentEvents';

export function parseArtifactSnapshotPath(path: string): { runId: string; sourcePath: string } | null {
  const snapshot = path.match(/^\.artifacts\/([^/]+)\/[a-f0-9]{64}\/(.+)$/);
  return snapshot ? { runId: snapshot[1], sourcePath: snapshot[2] } : null;
}

function groupArtifactSnapshots(artifacts: ArtifactRecord[], groupBy: 'filename' | 'sourcePath') {
  const runsByKey = new Map<string, Set<string>>();
  return artifacts.map((artifact) => {
    const snapshot = parseArtifactSnapshotPath(artifact.path ?? '');
    const sourcePath = snapshot?.sourcePath ?? artifact.path ?? artifact.filename;
    const key = groupBy === 'filename' ? artifact.filename : sourcePath;
    const runs = runsByKey.get(key) ?? new Set<string>();
    if (snapshot) {
      runs.add(snapshot.runId);
      runsByKey.set(key, runs);
    }
    return { artifact, sourcePath, runId: snapshot?.runId, runs };
  });
}

export function getArtifactRunLabels(artifacts: ArtifactRecord[]) {
  const labels = new Map<string, { runId: string; tag: string; name: string; title: string }>();
  for (const { artifact, sourcePath, runId, runs } of groupArtifactSnapshots(artifacts, 'filename')) {
    if (!runId || runs.size < 2) continue;
    const tag = `#${runId.slice(-8)}`;
    labels.set(artifact.id, { runId, tag, name: `${artifact.filename} ${tag}`, title: `${sourcePath} ${tag}` });
  }
  return labels;
}

export function getArtifactZipTargets(artifacts: ArtifactRecord[]) {
  return groupArtifactSnapshots(artifacts, 'sourcePath').map(({ artifact, sourcePath, runId, runs }) => ({
    id: artifact.id,
    name: artifact.filename,
    path: runId && runs.size > 1 ? `${runId}/${sourcePath}` : sourcePath,
    sizeBytes: artifact.sizeBytes,
  }));
}

export function resolveArtifactReference(
  artifacts: ArtifactRecord[],
  filename: string,
  runId?: string,
): ArtifactRecord | undefined {
  const reference = filename.trim().replace(/^(\.\/)+/, '');
  if (!reference) return;
  const matches = artifacts.filter((item) => {
    const path = item.path || item.filename;
    const snapshot = parseArtifactSnapshotPath(path);
    if (runId && snapshot?.runId !== runId) return false;
    const sourcePath = snapshot?.sourcePath ?? path;
    return (
      path === reference ||
      sourcePath === reference ||
      (!reference.includes('/') && sourcePath.split('/').pop() === reference)
    );
  });
  return matches.length === 1 ? matches[0] : undefined;
}

function formatBytes(sizeBytes: number | undefined): string {
  const bytes = Number.isFinite(sizeBytes) ? Number(sizeBytes) : 0;
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${bytes} B`;
}

function formatTime(value: string | undefined): string {
  if (!value) return 'live';
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

function artifactType(path: string, mimeType: string, previewKind: string): ArtifactRecord['type'] {
  const normalizedPath = path.toLowerCase();
  const normalizedMime = mimeType.toLowerCase();
  const normalizedPreview = previewKind.toLowerCase();
  if (normalizedMime.startsWith('image/') || normalizedPreview === 'image') return 'image';
  if (normalizedPath.endsWith('.ipynb') || normalizedPreview === 'notebook') return 'notebook';
  return 'data';
}

export function handleArtifactCreated(artifacts: ArtifactRecord[], event: AgentEvent): ArtifactRecord[] {
  const metadata = event.metadata ?? {};
  const id = typeof metadata.id === 'string' ? metadata.id : typeof metadata.path === 'string' ? metadata.path : '';
  const name = typeof metadata.name === 'string' ? metadata.name : id;
  const path = typeof metadata.path === 'string' ? metadata.path : name;
  if (!id || !name || !path) return artifacts;
  if (artifacts.some((artifact) => artifact.id === id || artifact.path === path)) return artifacts;
  const mimeType = typeof metadata.mime_type === 'string' ? metadata.mime_type : 'application/octet-stream';
  const previewKind = typeof metadata.preview_kind === 'string' ? metadata.preview_kind : '';
  const sizeBytes = typeof metadata.size_bytes === 'number' ? metadata.size_bytes : 0;
  return dedupeArtifactsByPath([
    ...artifacts,
    {
      id,
      filename: name,
      size: formatBytes(sizeBytes),
      type: artifactType(path, mimeType, previewKind),
      generatedAt: formatTime(event.timestamp),
      path,
      mimeType,
      sizeBytes,
      previewKind,
      sha256: typeof metadata.sha256 === 'string' ? metadata.sha256 : undefined,
    },
  ]);
}

export function dedupeArtifactsByPath(artifacts: ArtifactRecord[]): ArtifactRecord[] {
  const byPath = new Map<string, ArtifactRecord>();
  for (const artifact of artifacts) {
    const path = artifact.path || artifact.filename || artifact.id;
    if (!path) continue;
    const snapshot = parseArtifactSnapshotPath(path);
    const displayPath = snapshot ? `snapshot:${snapshot.runId}:${snapshot.sourcePath}` : `path:${path}`;
    byPath.set(displayPath, artifact);
  }
  return Array.from(byPath.values());
}
