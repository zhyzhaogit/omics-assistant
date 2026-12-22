import { afterEach, describe, expect, it, vi } from 'vitest';
import { buildBinaryZip, createZipBlob, fetchAndDownloadArtifactsZip } from './zip';
import * as downloadMod from './download';

afterEach(() => {
  vi.restoreAllMocks();
});

async function readBlobBytes(blob: Blob): Promise<Uint8Array> {
  if (typeof blob.arrayBuffer === 'function') {
    return new Uint8Array(await blob.arrayBuffer());
  }
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(new Uint8Array(reader.result as ArrayBuffer));
    reader.onerror = () => reject(reader.error);
    reader.readAsArrayBuffer(blob);
  });
}

describe('pure-JS ZIP builder', () => {
  it('writes valid PKZIP local headers, EOCD record, and sanitizes traversal names', async () => {
    const blob = createZipBlob([
      { name: '../results/summary.csv', content: 'gene,fc\nTP53,2.1\n' },
      { name: '/nested/./plot.bin', content: new Uint8Array([1, 2, 3, 4]) },
    ]);
    expect(blob.type).toBe('application/zip');

    const bytes = await readBlobBytes(blob);
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    expect(view.getUint32(0, true)).toBe(0x04034b50); // Local file header signature
    expect(view.getUint32(bytes.length - 22, true)).toBe(0x06054b50); // EOCD signature
    expect(view.getUint16(bytes.length - 12, true)).toBe(2); // entry count

    const text = new TextDecoder().decode(bytes);
    expect(text).toContain('results/summary.csv');
    expect(text).toContain('nested/plot.bin');
    expect(text).not.toContain('../');
  });

  it('builds binary zips with buildBinaryZip', async () => {
    const blob = buildBinaryZip([{ name: 'a.txt', data: new TextEncoder().encode('hello') }]);
    const bytes = await readBlobBytes(blob);
    expect(bytes.length).toBeGreaterThan(22);
    expect(new TextDecoder().decode(bytes)).toContain('hello');
  });

  it('deduplicates colliding paths, caps concurrency, and triggers download', async () => {
    const downloadSpy = vi.spyOn(downloadMod, 'downloadContent').mockImplementation(() => undefined);
    let inFlight = 0;
    let peakInFlight = 0;
    const progress: Array<[number, number, string]> = [];

    const result = await fetchAndDownloadArtifactsZip(
      'sess-1',
      [
        { id: 'a1', name: 'dup.csv', path: 'results/dup.csv', sizeBytes: 4 },
        { id: 'a2', name: 'dup.csv', path: 'results/dup.csv', sizeBytes: 4 },
        { id: 'a3', name: 'c.csv', path: 'results/c.csv', sizeBytes: 4 },
      ],
      async (_sid, target) => {
        inFlight += 1;
        peakInFlight = Math.max(peakInFlight, inFlight);
        await Promise.resolve();
        inFlight -= 1;
        return new TextEncoder().encode(`d:${target.id}`).buffer;
      },
      {
        concurrency: 2,
        zipFilename: 'bundle.zip',
        onProgress: (done, total, name) => progress.push([done, total, name]),
      },
    );

    expect(peakInFlight).toBeLessThanOrEqual(2);
    expect(result).toEqual({ fileCount: 3, totalBytes: 12, zipFilename: 'bundle.zip' });
    expect(progress).toHaveLength(3);
    expect(downloadSpy).toHaveBeenCalledOnce();
    const [filename, blobArg, mime] = downloadSpy.mock.calls[0];
    expect(filename).toBe('bundle.zip');
    expect(mime).toBe('application/zip');
    const text = new TextDecoder().decode(await readBlobBytes(blobArg as Blob));
    expect(text).toContain('results/dup.csv');
    expect(text).toContain('results/dup (2).csv');
    expect(text).toContain('results/c.csv');
  });

  it('rejects empty selections and enforces maxTotalBytes before and during download', async () => {
    const downloadSpy = vi.spyOn(downloadMod, 'downloadContent').mockImplementation(() => undefined);

    await expect(
      fetchAndDownloadArtifactsZip('s', [], async () => new ArrayBuffer(0)),
    ).rejects.toThrow(/No artifacts/);

    await expect(
      fetchAndDownloadArtifactsZip(
        's',
        [{ id: 'big', name: 'big.h5ad', sizeBytes: 200 }],
        async () => new ArrayBuffer(10),
        { maxTotalBytes: 100 },
      ),
    ).rejects.toThrow(/limit/i);

    await expect(
      fetchAndDownloadArtifactsZip(
        's',
        [{ id: 'lie', name: 'lie.h5ad', sizeBytes: 10 }],
        async () => new ArrayBuffer(150),
        { maxTotalBytes: 100 },
      ),
    ).rejects.toThrow(/safety limit/i);

    expect(downloadSpy).not.toHaveBeenCalled();
  });
});
