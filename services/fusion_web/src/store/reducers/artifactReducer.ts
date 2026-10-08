import type { AgentEvent, ArtifactRecord } from '../../domain/agentEvents';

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
    },
  ]);
}

export function dedupeArtifactsByPath(artifacts: ArtifactRecord[]): ArtifactRecord[] {
  const byPath = new Map<string, ArtifactRecord>();
  for (const artifact of artifacts) {
    const path = artifact.path || artifact.filename || artifact.id;
    if (!path) continue;
    const snapshot = path.match(/^\.artifacts\/([^/]+)\/[a-f0-9]{64}\/(.+)$/);
    const displayPath = snapshot ? `snapshot:${snapshot[1]}:${snapshot[2]}` : `path:${path}`;
    byPath.set(displayPath, artifact);
  }
  return Array.from(byPath.values());
}
