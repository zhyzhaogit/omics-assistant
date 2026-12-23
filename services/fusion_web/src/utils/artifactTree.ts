import type { ArtifactTreeNode } from '../api/fusionClient';
import { parseArtifactSnapshotPath } from '../store/reducers/artifactReducer';
import type { Artifact } from '../store/storeHelpers';

const INTERMEDIATE_DIR_SEGMENTS = new Set([
  'tmp',
  'temp',
  'logs',
  'log',
  'intermediate',
  'intermediates',
  'cache',
  'scratch',
  '__pycache__',
  '.tmp',
]);

const INTERMEDIATE_EXTENSIONS = [
  '.log',
  '.tmp',
  '.bak',
  '.pyc',
  '.pyo',
  '.err',
  '.out',
  '.pid',
  '.lock',
];

export type ArtifactTier = 'deliverable' | 'intermediate';

export function classifyArtifactTier(artifact: Pick<Artifact, 'filename' | 'path'>): ArtifactTier {
  const rawPath = artifact.path || artifact.filename || '';
  const sourcePath = (parseArtifactSnapshotPath(rawPath)?.sourcePath ?? rawPath).replace(/\\/g, '/');
  const normalized = sourcePath.toLowerCase();
  const segments = normalized.split('/').filter(Boolean);
  const dirs = segments.slice(0, -1);
  const baseName = (segments[segments.length - 1] ?? artifact.filename.toLowerCase()).trim();

  if (dirs.some((seg) => INTERMEDIATE_DIR_SEGMENTS.has(seg))) {
    return 'intermediate';
  }
  if (
    baseName.startsWith('.') ||
    baseName.startsWith('tmp_') ||
    baseName.startsWith('temp_') ||
    baseName.startsWith('debug_') ||
    baseName.startsWith('intermediate_') ||
    baseName === 'stdout.txt' ||
    baseName === 'stderr.txt'
  ) {
    return 'intermediate';
  }
  if (INTERMEDIATE_EXTENSIONS.some((ext) => baseName.endsWith(ext))) {
    return 'intermediate';
  }
  return 'deliverable';
}

export interface DisplayTreeNode {
  type: 'file' | 'directory';
  name: string;
  path: string;
  children?: DisplayTreeNode[];
  artifactId?: string;
  sha256?: string | null;
  sizeLabel?: string;
}

function flattenTreeFiles(nodes: ArtifactTreeNode[]): ArtifactTreeNode[] {
  const files: ArtifactTreeNode[] = [];
  for (const node of nodes) {
    if (node.type === 'file') {
      files.push(node);
    } else if (Array.isArray(node.children)) {
      files.push(...flattenTreeFiles(node.children));
    }
  }
  return files;
}

function formatNodeBytes(sizeBytes: number | undefined): string | undefined {
  if (typeof sizeBytes !== 'number' || !Number.isFinite(sizeBytes)) return undefined;
  if (sizeBytes >= 1024 * 1024) return `${(sizeBytes / (1024 * 1024)).toFixed(1)} MB`;
  if (sizeBytes >= 1024) return `${Math.round(sizeBytes / 1024)} KB`;
  return `${sizeBytes} B`;
}

export function buildLogicalDisplayTree(
  rawNodes: ArtifactTreeNode[],
  artifacts: Artifact[],
  filterIds?: Set<string>,
): DisplayTreeNode[] {
  const artifactsById = new Map(artifacts.map((a) => [a.id, a]));
  const flatFiles = flattenTreeFiles(rawNodes);
  const root = new Map<
    string,
    DisplayTreeNode & {
      _childrenMap?: Map<string, DisplayTreeNode & { _childrenMap?: Map<string, unknown> }>;
    }
  >();

  const insertFile = (
    displayPath: string,
    info: { artifactId?: string; name: string; sha256?: string | null; sizeLabel?: string },
  ) => {
    const cleanPath = displayPath.replace(/^\/+/, '');
    const parts = cleanPath.split('/').filter(Boolean);
    if (parts.length === 0) return;

    let currentMap = root;
    const prefix: string[] = [];
    for (let i = 0; i < parts.length - 1; i += 1) {
      const segment = parts[i];
      prefix.push(segment);
      const dirKey = `dir:${segment}`;
      let dirNode = currentMap.get(dirKey);
      if (!dirNode) {
        dirNode = {
          type: 'directory',
          name: segment,
          path: prefix.join('/'),
          _childrenMap: new Map(),
        };
        currentMap.set(dirKey, dirNode);
      }
      currentMap = dirNode._childrenMap as typeof root;
    }

    const fileName = parts[parts.length - 1];
    const fileKey = `file:${info.artifactId ?? cleanPath}`;
    currentMap.set(fileKey, {
      type: 'file',
      name: info.name || fileName,
      path: cleanPath,
      artifactId: info.artifactId,
      sha256: info.sha256,
      sizeLabel: info.sizeLabel,
    });
  };

  for (const fileNode of flatFiles) {
    if (filterIds && fileNode.id && !filterIds.has(fileNode.id)) continue;
    const matched = fileNode.id ? artifactsById.get(fileNode.id) : undefined;
    const snapshot = parseArtifactSnapshotPath(fileNode.path || '');
    const logicalPath = snapshot ? snapshot.sourcePath : fileNode.path || fileNode.name;
    insertFile(logicalPath, {
      artifactId: fileNode.id,
      name: fileNode.name,
      sha256: fileNode.sha256 ?? matched?.sha256 ?? null,
      sizeLabel: matched?.size ?? formatNodeBytes(fileNode.size_bytes),
    });
  }

  const finalize = (map: typeof root): DisplayTreeNode[] => {
    const items = Array.from(map.values()).map((entry) => {
      if (entry.type === 'directory' && entry._childrenMap) {
        return {
          type: 'directory' as const,
          name: entry.name,
          path: entry.path,
          children: finalize(entry._childrenMap as typeof root),
        };
      }
      return {
        type: 'file' as const,
        name: entry.name,
        path: entry.path,
        artifactId: entry.artifactId,
        sha256: entry.sha256,
        sizeLabel: entry.sizeLabel,
      };
    });
    return items.sort((a, b) => {
      if (a.type !== b.type) return a.type === 'directory' ? -1 : 1;
      return a.name.localeCompare(b.name);
    });
  };

  return finalize(root);
}
