import { describe, expect, it } from 'vitest';
import { normalizeSseChunk, parseSseChunk, streamSseResponse } from './sseClient';

describe('sseClient CRLF normalization', () => {
  it('normalizes CRLF and bare CR chunk boundaries cleanly', () => {
    const first = normalizeSseChunk('event: trace\r', false);
    expect(first).toEqual({ text: 'event: trace', carryCr: true });

    const second = normalizeSseChunk('\ndata: {"type":"trace"}\r\n\r\n', first.carryCr);
    expect(second).toEqual({ text: '\ndata: {"type":"trace"}\n\n', carryCr: false });

    const messages: Array<{ event?: string; data: string }> = [];
    const remainder = parseSseChunk(first.text + second.text, (msg) => messages.push(msg));
    expect(remainder).toBe('');
    expect(messages).toEqual([{ event: 'trace', data: '{"type":"trace"}' }]);
  });

  it('streams SSE events split across CRLF boundaries and ignores keepalive comments', async () => {
    const encoder = new TextEncoder();
    const chunks = [
      ': keepalive\r\n\r\n',
      'event: install_stdout\r',
      '\ndata: {"type":"install_stdout","content":"hello"}\r\n\r',
      '\nevent: install_completed\r\ndata: {"type":"install_completed","metadata":{"ok":true}}\r\n\r\n',
    ];
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        for (const chunk of chunks) {
          controller.enqueue(encoder.encode(chunk));
        }
        controller.close();
      },
    });
    const events: Array<{ type?: string; content?: string; metadata?: Record<string, unknown> | null }> = [];
    await streamSseResponse(new Response(body), (evt) => events.push(evt));
    expect(events).toEqual([
      { type: 'install_stdout', content: 'hello' },
      { type: 'install_completed', metadata: { ok: true } },
    ]);
  });
});
