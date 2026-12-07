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

describe('FusionClient scientific report transport', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('encodes an explicit run identity when loading a scientific report', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({
      report: {
        report_id: 'report-1',
        run_id: 'run/treated vs control',
        session_id: 'session-1',
        title: 'Report',
        abstract: 'Summary',
        markdown_content: '# Report',
      },
    }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
    vi.stubGlobal('fetch', fetchMock);

    await new FusionClient('http://example.test').getScientificReport('session-1', 'run/treated vs control');

    expect(fetchMock).toHaveBeenCalledWith(
      'http://example.test/api/v1/sessions/session-1/scientific-report?run_id=run%2Ftreated%20vs%20control',
      expect.anything(),
    );
  });

  it('submits the required run identity in the sign-off body', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({
      status: 'signed',
      signoff: {
        signoff_id: 'signoff-1',
        run_id: 'run-1',
        session_id: 'session-1',
        signer_name: 'Scientist',
        signer_role: 'PI',
        decision: 'approved',
        signature_hash: 'hash',
        signed_at: '2026-10-11T00:00:00Z',
      },
      report: {
        report_id: 'report-1',
        run_id: 'run-1',
        session_id: 'session-1',
        title: 'Report',
        abstract: 'Summary',
        markdown_content: '# Report',
      },
    }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
    vi.stubGlobal('fetch', fetchMock);

    await new FusionClient('http://example.test').submitScientistSignoff('session-1', {
      run_id: 'run-1',
      signer_name: 'Scientist',
      review_notes: 'Reviewed',
    });

    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(JSON.parse(String(init.body))).toEqual({
      run_id: 'run-1',
      signer_name: 'Scientist',
      review_notes: 'Reviewed',
    });
  });

  it('encodes an explicit run identity when exporting a dossier', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response('zip', { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);

    await new FusionClient('http://example.test').exportResearchDossier('session-1', 'run/1');

    expect(fetchMock).toHaveBeenCalledWith(
      'http://example.test/api/v1/sessions/session-1/export-dossier?run_id=run%2F1',
      expect.anything(),
    );
  });
});
