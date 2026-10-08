import { afterEach, describe, expect, it, vi } from 'vitest';
import { FusionClient } from './fusionClient';

function okEventStream(): Response {
  return new Response('', { status: 200, headers: { 'Content-Type': 'text/event-stream' } });
}

describe('FusionClient.streamMessage', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('serializes an explicit study design under design_context', async () => {
    const fetchMock = vi.fn().mockResolvedValue(okEventStream());
    vi.stubGlobal('fetch', fetchMock);
    const designContext = {
      modality: 'bulk_rna_seq' as const,
      matrix_file_id: 'matrix-1',
      metadata_file_id: 'metadata-1',
      condition_col: 'condition',
      contrast: ['treated', 'control'] as [string, string],
      covariates: [],
    };

    await new FusionClient('http://example.test').streamMessage(
      'session-1', 'compare', ['uploads/counts.csv'], vi.fn(), undefined, designContext,
    );

    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(JSON.parse(String(init.body))).toEqual({
      message: 'compare',
      files: ['uploads/counts.csv'],
      design_context: designContext,
    });
  });

  it('does not add design_context to ordinary messages', async () => {
    const fetchMock = vi.fn().mockResolvedValue(okEventStream());
    vi.stubGlobal('fetch', fetchMock);

    await new FusionClient('http://example.test').streamMessage('session-1', 'hello', [], vi.fn());

    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(JSON.parse(String(init.body))).toEqual({ message: 'hello', files: [] });
  });
});
