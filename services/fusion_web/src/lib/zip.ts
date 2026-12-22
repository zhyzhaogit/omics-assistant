import { downloadContent } from './download';

/**
 * Lightweight, zero-dependency pure-JS ZIP builder (STORE mode + CRC32).
 * Produces a valid standard .zip Blob compatible with Windows Explorer, macOS Archive Utility, and unzip.
 */

const CRC_TABLE = (() => {
  const table = new Uint32Array(256);
  for (let i = 0; i < 256; i++) {
    let c = i;
    for (let k = 0; k < 8; k++) {
      c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    }
    table[i] = c >>> 0;
  }
  return table;
})();

function crc32(data: Uint8Array): number {
  let crc = 0xffffffff;
  for (let i = 0; i < data.length; i++) {
    crc = CRC_TABLE[(crc ^ data[i]) & 0xff] ^ (crc >>> 8);
  }
  return (crc ^ 0xffffffff) >>> 0;
}

export interface ZipEntryInput {
  name: string;
  content: string | Uint8Array;
}

export interface BinaryZipEntry {
  name: string;
  data: Uint8Array;
}

export interface ZipArtifactTarget {
  id: string;
  name: string;
  path?: string;
  sizeBytes?: number;
}

export interface FetchArtifactsZipOptions {
  zipFilename?: string;
  concurrency?: number;
  maxTotalBytes?: number;
  onProgress?: (completed: number, total: number, currentName: string) => void;
  signal?: AbortSignal;
}

export interface FetchArtifactsZipResult {
  fileCount: number;
  totalBytes: number;
  zipFilename: string;
}

const DEFAULT_ZIP_CONCURRENCY = 4;
const DEFAULT_MAX_ZIP_BYTES = 50 * 1024 * 1024; // 50 MB safety guard

function sanitizeZipEntryName(rawName: string): string {
  const normalized = rawName.replace(/\\/g, '/').replace(/^\/+/, '');
  const safeSegments = normalized
    .split('/')
    .map((seg) => seg.trim())
    .filter((seg) => seg.length > 0 && seg !== '.' && seg !== '..');
  return safeSegments.length > 0 ? safeSegments.join('/') : 'file';
}

function deduplicateZipName(candidate: string, usedNames: Set<string>): string {
  const safe = sanitizeZipEntryName(candidate);
  if (!usedNames.has(safe)) {
    usedNames.add(safe);
    return safe;
  }
  const slashIdx = safe.lastIndexOf('/');
  const dir = slashIdx >= 0 ? safe.slice(0, slashIdx + 1) : '';
  const base = slashIdx >= 0 ? safe.slice(slashIdx + 1) : safe;
  const dotIdx = base.lastIndexOf('.');
  const stem = dotIdx > 0 ? base.slice(0, dotIdx) : base;
  const ext = dotIdx > 0 ? base.slice(dotIdx) : '';

  let counter = 2;
  while (usedNames.has(`${dir}${stem} (${counter})${ext}`)) {
    counter += 1;
  }
  const unique = `${dir}${stem} (${counter})${ext}`;
  usedNames.add(unique);
  return unique;
}

export function createZipBlob(entries: ZipEntryInput[]): Blob {
  const encoder = new TextEncoder();
  const localParts: Uint8Array[] = [];
  const centralParts: Uint8Array[] = [];
  let offset = 0;

  for (const entry of entries) {
    const safeName = sanitizeZipEntryName(entry.name);
    const nameBytes = encoder.encode(safeName);
    const data = typeof entry.content === 'string' ? encoder.encode(entry.content) : entry.content;
    const crc = crc32(data);
    const size = data.length;

    // Local File Header (30 bytes + filename)
    const lfh = new Uint8Array(30 + nameBytes.length);
    const lv = new DataView(lfh.buffer);
    lv.setUint32(0, 0x04034b50, true); // local header signature
    lv.setUint16(4, 20, true); // version needed to extract
    lv.setUint16(6, 0x0800, true); // UTF-8 flag
    lv.setUint16(8, 0, true); // compression method: STORE
    lv.setUint16(10, 0, true); // mod time
    lv.setUint16(12, 0, true); // mod date
    lv.setUint32(14, crc, true);
    lv.setUint32(18, size, true); // compressed size
    lv.setUint32(22, size, true); // uncompressed size
    lv.setUint16(26, nameBytes.length, true);
    lv.setUint16(28, 0, true); // extra field length
    lfh.set(nameBytes, 30);

    localParts.push(lfh, data);

    // Central Directory Header (46 bytes + filename)
    const cdh = new Uint8Array(46 + nameBytes.length);
    const cv = new DataView(cdh.buffer);
    cv.setUint32(0, 0x02014b50, true); // central header signature
    cv.setUint16(4, 20, true); // version made by
    cv.setUint16(6, 20, true); // version needed
    cv.setUint16(8, 0x0800, true); // UTF-8 flag
    cv.setUint16(10, 0, true); // method: STORE
    cv.setUint16(12, 0, true);
    cv.setUint16(14, 0, true);
    cv.setUint32(16, crc, true);
    cv.setUint32(20, size, true);
    cv.setUint32(24, size, true);
    cv.setUint16(28, nameBytes.length, true);
    cv.setUint16(30, 0, true); // extra len
    cv.setUint16(32, 0, true); // comment len
    cv.setUint16(34, 0, true); // disk number
    cv.setUint16(36, 0, true); // internal attrs
    cv.setUint32(38, 0, true); // external attrs
    cv.setUint32(42, offset, true); // local header offset
    cdh.set(nameBytes, 46);

    centralParts.push(cdh);
    offset += lfh.length + data.length;
  }

  const centralSize = centralParts.reduce((acc, p) => acc + p.length, 0);
  const eocd = new Uint8Array(22);
  const ev = new DataView(eocd.buffer);
  ev.setUint32(0, 0x06054b50, true); // EOCD signature
  ev.setUint16(4, 0, true);
  ev.setUint16(6, 0, true);
  ev.setUint16(8, entries.length, true);
  ev.setUint16(10, entries.length, true);
  ev.setUint32(12, centralSize, true);
  ev.setUint32(16, offset, true);
  ev.setUint16(20, 0, true);

  return new Blob([...localParts, ...centralParts, eocd] as BlobPart[], {
    type: 'application/zip',
  });
}

export function buildBinaryZip(entries: BinaryZipEntry[]): Blob {
  return createZipBlob(entries.map((entry) => ({ name: entry.name, content: entry.data })));
}

export async function fetchAndDownloadArtifactsZip(
  sessionId: string,
  artifacts: ZipArtifactTarget[],
  fetchBytes: (sessionId: string, artifact: ZipArtifactTarget, signal?: AbortSignal) => Promise<ArrayBuffer>,
  opts: FetchArtifactsZipOptions = {},
): Promise<FetchArtifactsZipResult> {
  if (artifacts.length === 0) {
    throw new Error('No artifacts selected for ZIP download');
  }

  const concurrency = Math.max(1, Math.floor(opts.concurrency ?? DEFAULT_ZIP_CONCURRENCY));
  const maxTotalBytes = opts.maxTotalBytes ?? DEFAULT_MAX_ZIP_BYTES;
  const zipFilename = opts.zipFilename ?? `artifacts-${sessionId}.zip`;

  const estimatedBytes = artifacts.reduce(
    (sum, item) => sum + (typeof item.sizeBytes === 'number' && Number.isFinite(item.sizeBytes) ? item.sizeBytes : 0),
    0,
  );
  if (estimatedBytes > maxTotalBytes) {
    const limitMb = Math.round(maxTotalBytes / (1024 * 1024));
    throw new Error(`Selected artifacts exceed the ${limitMb} MB ZIP download limit`);
  }

  const usedNames = new Set<string>();
  const resolvedNames = artifacts.map((item) => deduplicateZipName(item.path || item.name || item.id, usedNames));
  const entries = new Array<BinaryZipEntry>(artifacts.length);

  let nextIndex = 0;
  let completed = 0;
  let totalBytes = 0;

  const runWorker = async (): Promise<void> => {
    while (nextIndex < artifacts.length) {
      if (opts.signal?.aborted) {
        throw new DOMException('Aborted', 'AbortError');
      }
      const currentIdx = nextIndex;
      nextIndex += 1;
      const artifact = artifacts[currentIdx];
      const buffer = await fetchBytes(sessionId, artifact, opts.signal);
      const data = new Uint8Array(buffer);
      totalBytes += data.byteLength;
      if (totalBytes > maxTotalBytes) {
        const limitMb = Math.round(maxTotalBytes / (1024 * 1024));
        throw new Error(`Downloaded artifacts exceed the ${limitMb} MB ZIP safety limit`);
      }
      entries[currentIdx] = {
        name: resolvedNames[currentIdx],
        data,
      };
      completed += 1;
      opts.onProgress?.(completed, artifacts.length, artifact.name);
    }
  };

  const workerCount = Math.min(concurrency, artifacts.length);
  await Promise.all(Array.from({ length: workerCount }, () => runWorker()));

  const blob = buildBinaryZip(entries);
  downloadContent(zipFilename, blob, 'application/zip');

  return {
    fileCount: entries.length,
    totalBytes,
    zipFilename,
  };
}
