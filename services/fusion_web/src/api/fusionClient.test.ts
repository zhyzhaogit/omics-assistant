import { afterEach, describe, expect, it, vi } from 'vitest';
import { FusionClient } from './fusionClient';

function okEventStream(): Response {
  return new Response('', { status: 200, headers: { 'Content-Type': 'text/event-stream' } });
}

describe('FusionClient.cancelRun', () => {
  afterEach(() => vi.unstubAllGlobals());

  const run = { id: 'current', session_id: 'session', status: 'cancelled' };
  const confirmed = { run, accepted: true, terminated: true, namespace_reset: false };

  it.each([
    { run: { ...run, id: 'previous' } },
    { run: { ...run, session_id: 'other' } },
    { run: { ...run, status: 'running' } },
    { accepted: false },
    { terminated: 'false' },
    { namespace_reset: 'true' },
  ])('checks cancellation identity and the terminal receipt for %j', async (change) => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ ...confirmed, ...change }, { status: 202 })));
    await expect(new FusionClient().cancelRun('session', 'current')).rejects.toThrow(/cancellation/i);
  });

  it.each([
    confirmed,
    { ...confirmed, terminated: false, run: { ...run, status: 'running' } },
  ])('accepts a matching cancellation receipt with terminated=$terminated', async (receipt) => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json(receipt, { status: 202 })));
    await expect(new FusionClient().cancelRun('session', 'current')).resolves.toEqual(receipt);
  });
});

describe('FusionClient.streamMessage', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('binds the run header before the first event even if the body fails', async () => {
    const headers = { 'X-Run-Id': 'run-started', 'Content-Type': 'text/event-stream' };
    const response = new Response(null, { headers });
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response));
    const onEvent = Object.assign(vi.fn<() => void>(), { onRunId: vi.fn() });
    await expect(new FusionClient().streamMessage('session-1', 'hello', [], onEvent)).rejects.toThrow(
      'response body is unavailable',
    );
    expect(onEvent.onRunId).toHaveBeenCalledWith('run-started');
    expect(onEvent).not.toHaveBeenCalled();
  });

  it('posts only the original text, empty files and owning run on retry', async () => {
    const fetchMock = vi.fn().mockResolvedValue(okEventStream());
    vi.stubGlobal('fetch', fetchMock);
    await new FusionClient().streamMessage('s', '  original  ', { retryRunId: 'first' }, () => {});
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toContain('/sessions/s/messages');
    expect(init.method).toBe('POST');
    expect(JSON.parse(init.body)).toEqual({ message: '  original  ', files: [], retry_run_id: 'first' });
  });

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
      'session-1',
      'compare',
      ['uploads/counts.csv'],
      () => {},
      undefined,
      designContext,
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

    await new FusionClient('http://example.test').streamMessage('session-1', 'hello', [], () => {});

    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(JSON.parse(String(init.body))).toEqual({ message: 'hello', files: [] });
  });

  it('sends row identities only for explicitly selected custom slugs', async () => {
    const fetchMock = vi.fn().mockResolvedValue(okEventStream());
    vi.stubGlobal('fetch', fetchMock);
    const selected = ['custom:table', 'builtin', 'custom:missing', 'custom:empty'];
    await new FusionClient().streamMessage(
      'session-1',
      'Review',
      [],
      () => {},
      undefined,
      undefined,
      'run',
      selected,
      'profile-1',
      { 'custom:table': 'row-1', 'custom:unselected': 'row-2', builtin: 'row-3', 'custom:empty': '' },
    );
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({
      message: 'Review',
      files: [],
      execution_mode: 'run',
      selected_skills: selected,
      selected_custom_skill_ids: { 'custom:table': 'row-1' },
      model_profile_id: 'profile-1',
    });
  });

  it.each([
    { selected: undefined },
    { selected: ['builtin'] },
    { selected: ['custom:missing'] },
  ])('omits an empty custom identity map for $selected', async ({ selected }) => {
    const fetchMock = vi.fn().mockResolvedValue(okEventStream());
    vi.stubGlobal('fetch', fetchMock);
    await new FusionClient().streamMessage(
      'session-1',
      'Review',
      [],
      () => {},
      undefined,
      undefined,
      'run',
      selected,
      null,
      { 'custom:other': 'private-row' },
    );
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).not.toHaveProperty('selected_custom_skill_ids');
  });

  it('serializes execution_mode when explicitly provided', async () => {
    const fetchMock = vi.fn().mockResolvedValue(okEventStream());
    vi.stubGlobal('fetch', fetchMock);

    await new FusionClient('http://example.test').streamMessage(
      'session-1',
      'Inspect counts before DESeq2',
      ['uploads/counts.csv'],
      () => {},
      undefined,
      undefined,
      'plan',
    );

    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(JSON.parse(String(init.body))).toEqual({
      message: 'Inspect counts before DESeq2',
      files: ['uploads/counts.csv'],
      execution_mode: 'plan',
    });
  });
});

describe('FusionClient.decidePlanApproval (P1-6 HITL)', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('submits approve action without empty feedback field', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          approval: {
            approval_id: 'appr-1',
            session_id: 'session-1',
            run_id: 'run-1',
            status: 'approved',
          },
          action: 'approve',
          resumed: true,
          run: { id: 'run-1', session_id: 'session-1', status: 'running' },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    vi.stubGlobal('fetch', fetchMock);

    const res = await new FusionClient('http://example.test').decidePlanApproval(
      'session-1',
      'run-1',
      'appr-1',
      'approve',
    );

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe('http://example.test/api/v1/sessions/session-1/runs/run-1/plan-approval');
    expect(init.method).toBe('POST');
    expect(JSON.parse(String(init.body))).toEqual({
      approval_id: 'appr-1',
      action: 'approve',
    });
    expect(res.resumed).toBe(true);
    expect(res.run?.status).toBe('running');
  });

  it('submits edit_and_resume with trimmed user feedback', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          approval: {
            approval_id: 'appr-2',
            session_id: 'session-1',
            run_id: 'run-2',
            status: 'approved',
            feedback: '改用 R DESeq2 并指定 Control 为参考组',
          },
          action: 'edit_and_resume',
          resumed: true,
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    vi.stubGlobal('fetch', fetchMock);

    await new FusionClient('http://example.test').decidePlanApproval(
      'session-1',
      'run-2',
      'appr-2',
      'edit_and_resume',
      '  改用 R DESeq2 并指定 Control 为参考组  ',
    );

    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(JSON.parse(String(init.body))).toEqual({
      approval_id: 'appr-2',
      action: 'edit_and_resume',
      feedback: '改用 R DESeq2 并指定 Control 为参考组',
    });
  });

  it('submits reject action with optional feedback', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          approval: {
            approval_id: 'appr-3',
            session_id: 'session-1',
            run_id: 'run-3',
            status: 'rejected',
            feedback: 'Need batch covariate first',
          },
          action: 'reject',
          resumed: false,
          run: { id: 'run-3', session_id: 'session-1', status: 'cancelled' },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    vi.stubGlobal('fetch', fetchMock);

    const res = await new FusionClient('http://example.test').decidePlanApproval(
      'session-1',
      'run-3',
      'appr-3',
      'reject',
      'Need batch covariate first',
    );

    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(JSON.parse(String(init.body))).toEqual({
      approval_id: 'appr-3',
      action: 'reject',
      feedback: 'Need batch covariate first',
    });
    expect(res.run?.status).toBe('cancelled');
  });
});

describe('FusionClient scientific report transport', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('encodes an explicit run identity when loading a scientific report', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          report: {
            report_id: 'report-1',
            run_id: 'run/treated vs control',
            session_id: 'session-1',
            title: 'Report',
            abstract: 'Summary',
            markdown_content: '# Report',
          },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    vi.stubGlobal('fetch', fetchMock);

    await new FusionClient('http://example.test').getScientificReport('session-1', 'run/treated vs control');

    expect(fetchMock).toHaveBeenCalledWith(
      'http://example.test/api/v1/sessions/session-1/scientific-report?run_id=run%2Ftreated%20vs%20control',
      expect.anything(),
    );
  });

  it('submits the required run identity in the sign-off body', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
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
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    vi.stubGlobal('fetch', fetchMock);

    await new FusionClient('http://example.test').submitScientistSignoff('session-1', {
      run_id: 'run-1',
      signer_name: 'Scientist',
      signer_role: 'Editor',
      decision: 'APPROVED_WITH_CAVEATS',
      review_notes: 'Reviewed',
    });

    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(JSON.parse(String(init.body))).toEqual({
      run_id: 'run-1',
      signer_name: 'Scientist',
      signer_role: 'Editor',
      decision: 'APPROVED_WITH_CAVEATS',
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

describe('FusionClient.createReplay', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('prefers authoritative view_url returned by the backend', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          id: 'share-abc',
          view_url: '/replay/share-abc/view',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    vi.stubGlobal('fetch', fetchMock);

    const url = await new FusionClient('http://example.test').createReplay('session-1');

    expect(url).toBe('/replay/share-abc/view');
  });

  it('falls back to /replay/{shareId}/view when view_url is omitted', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          id: 'share/with space',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    vi.stubGlobal('fetch', fetchMock);

    const url = await new FusionClient('http://example.test').createReplay('session-1');

    expect(url).toBe('/replay/share%2Fwith%20space/view');
  });

  it('throws when both view_url and id are missing', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({}), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);

    await expect(new FusionClient('http://example.test').createReplay('session-1')).rejects.toThrow('missing share id');
  });
});

describe('FusionClient.streamRunEvents', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('connects to /runs/{runId}/stream with after_sequence and Last-Event-ID and parses SSE id as sequence', async () => {
    const sseBody = [
      'id: 4\nevent: trace\ndata: {"type":"trace","run_id":"run-1","content":"step 4"}\n\n',
      'id: 5\nevent: final_answer\ndata: {"type":"final_answer","run_id":"run-1","content":"done"}\n\n',
    ].join('');
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(sseBody, {
        status: 200,
        headers: { 'Content-Type': 'text/event-stream' },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);
    const onOpen = vi.fn();
    const events: unknown[] = [];

    await new FusionClient('http://example.test').streamRunEvents('session-1', 'run-1', 3, {
      onOpen,
      onEvent: (event) => events.push(event),
    });

    expect(fetchMock).toHaveBeenCalledOnce();
    const [requestUrl, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    const headers = new Headers(init.headers);
    expect(requestUrl).toBe('http://example.test/api/v1/sessions/session-1/runs/run-1/stream?after_sequence=3');
    expect(init.method).toBe('GET');
    expect(headers.get('Accept')).toBe('text/event-stream');
    expect(headers.get('Last-Event-ID')).toBe('3');
    expect(onOpen).toHaveBeenCalledOnce();
    expect(events).toEqual([
      { type: 'trace', run_id: 'run-1', content: 'step 4', sequence: 4 },
      { type: 'final_answer', run_id: 'run-1', content: 'done', sequence: 5 },
    ]);
  });

  it('omits Last-Event-ID when afterSequence is 0 and disconnects cleanly via disconnectActiveStream', async () => {
    let capturedSignal: AbortSignal | undefined;
    const fetchMock = vi.fn().mockImplementation((_url: string, init?: RequestInit) => {
      capturedSignal = init?.signal ?? undefined;
      return new Promise<Response>((_resolve, reject) => {
        capturedSignal?.addEventListener('abort', () => {
          reject(new DOMException('Aborted', 'AbortError'));
        });
      });
    });
    vi.stubGlobal('fetch', fetchMock);

    const client = new FusionClient('http://example.test');
    const streamPromise = client.streamRunEvents('session-1', 'run-1', 0, { onEvent: vi.fn() });
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledOnce());

    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(new Headers(init.headers).get('Last-Event-ID')).toBeNull();
    expect(capturedSignal?.aborted).toBe(false);

    client.disconnectActiveStream();

    expect(capturedSignal?.aborted).toBe(true);
    await expect(streamPromise).rejects.toMatchObject({ name: 'AbortError' });
  });
});

describe('FusionClient Phase 1 contracts (getArtifactTree & capabilities)', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('fetches hierarchical artifact tree from /api/v1/sessions/{sessionId}/artifacts/tree', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          tree: [
            {
              type: 'directory',
              name: 'results',
              path: 'results',
              children: [
                {
                  type: 'file',
                  id: 'artifact-1',
                  name: 'de.csv',
                  path: 'results/de.csv',
                  mime_type: 'text/csv',
                  size_bytes: 512,
                  sha256: 'a'.repeat(64),
                },
              ],
            },
          ],
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    vi.stubGlobal('fetch', fetchMock);

    const tree = await new FusionClient('http://example.test').getArtifactTree('session/1');
    expect(fetchMock).toHaveBeenCalledWith(
      'http://example.test/api/v1/sessions/session%2F1/artifacts/tree',
      expect.anything(),
    );
    expect(tree).toHaveLength(1);
    expect(tree[0].name).toBe('results');
    expect(tree[0].children?.[0].id).toBe('artifact-1');
  });

  it('parses extended capabilities including model, max_steps, context_window_tokens, mcp_servers, and skills', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          runtime: {
            service: 'omics-assistant-runtime',
            model: 'claude-sonnet-4-5',
            max_steps: 20,
            context_window_tokens: 200000,
          },
          mcp_servers: [
            {
              name: 'chem',
              status: 'configured',
              transport: 'stdio',
              tool_count: 3,
              tools: ['chembl_search'],
              description: 'Chemistry MCP',
            },
          ],
          skills: {
            count: 1,
            items: [{ name: 'deseq2', description: 'RNA-seq guide' }],
          },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    vi.stubGlobal('fetch', fetchMock);

    const caps = await new FusionClient('http://example.test').getCapabilities();
    expect(caps.runtime?.model).toBe('claude-sonnet-4-5');
    expect(caps.runtime?.max_steps).toBe(20);
    expect(caps.runtime?.context_window_tokens).toBe(200000);
    expect(caps.mcp_servers?.[0].name).toBe('chem');
    expect(caps.skills?.count).toBe(1);
  });
});

describe('FusionClient Phase 3 endpoints (load-example & compact)', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('calls POST /api/v1/sessions/{id}/load-example with example_id and parses response', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          example_id: 'rna_seq_mini',
          files: [
            { id: 'f-1', name: 'counts.csv', path: 'uploads/counts.csv', mime_type: 'text/csv', size_bytes: 664 },
            { id: 'f-2', name: 'metadata.csv', path: 'uploads/metadata.csv', mime_type: 'text/csv', size_bytes: 134 },
          ],
          suggested_prompt: 'Run DESeq2 on counts.csv and metadata.csv',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    vi.stubGlobal('fetch', fetchMock);

    const res = await new FusionClient('http://example.test').loadExampleDataset('sess-1', 'rna_seq_mini');
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe('http://example.test/api/v1/sessions/sess-1/load-example');
    expect(init.method).toBe('POST');
    expect(JSON.parse(String(init.body))).toEqual({ example_id: 'rna_seq_mini' });
    expect(res.example_id).toBe('rna_seq_mini');
    expect(res.files).toHaveLength(2);
    expect(res.suggested_prompt).toBe('Run DESeq2 on counts.csv and metadata.csv');
  });

  it('calls POST /api/v1/sessions/{id}/compact with optional keep_recent_messages', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          compacted: true,
          summary: '## Research Memo',
          compacted_message_count: 6,
          remaining_message_count: 5,
          estimated_tokens_before: 95000,
          estimated_tokens_after: 12000,
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    vi.stubGlobal('fetch', fetchMock);

    const res = await new FusionClient('http://example.test').compactSession('sess-2', 4);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe('http://example.test/api/v1/sessions/sess-2/compact');
    expect(init.method).toBe('POST');
    expect(JSON.parse(String(init.body))).toEqual({ keep_recent_messages: 4 });
    expect(res.compacted).toBe(true);
    expect(res.compacted_message_count).toBe(6);
    expect(res.estimated_tokens_after).toBe(12000);
  });
});
