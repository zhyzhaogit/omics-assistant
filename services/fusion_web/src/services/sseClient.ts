export interface SseMessage {
  event?: string;
  data: string;
  id?: string;
  retry?: number;
}

export function normalizeSseChunk(raw: string, carryCr: boolean): { text: string; carryCr: boolean } {
  const combined = carryCr ? `\r${raw}` : raw;
  const endsWithCr = combined.endsWith('\r');
  const slice = endsWithCr ? combined.slice(0, -1) : combined;
  return {
    text: slice.replace(/\r\n/g, '\n').replace(/\r/g, '\n'),
    carryCr: endsWithCr,
  };
}

export function parseSseChunk(buffer: string, onMessage: (message: SseMessage) => void): string {
  const normalized = buffer.replace(/\r\n/g, '\n').replace(/\r/g, '\n');
  const blocks = normalized.split('\n\n');
  const remainder = blocks.pop() ?? '';
  for (const block of blocks) {
    const message: SseMessage = { data: '' };
    const dataLines: string[] = [];
    for (const line of block.split('\n')) {
      if (line.startsWith('event:')) message.event = line.slice(6).trim();
      else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim());
      else if (line.startsWith('id:')) message.id = line.slice(3).trim();
      else if (line.startsWith('retry:')) {
        const retry = Number(line.slice(6).trim());
        if (Number.isFinite(retry)) message.retry = retry;
      }
    }
    message.data = dataLines.join('\n');
    if (message.data) onMessage(message);
  }
  return remainder;
}

export async function streamSseResponse<T extends { type?: string; sequence?: number; metadata?: Record<string, unknown> | null }>(
  response: Response,
  onEvent: (event: T) => void,
  signal?: AbortSignal,
): Promise<void> {
  if (!response.body) throw new Error('SSE request failed: response body is unavailable');
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let carryCr = false;
  const onAbort = () => {
    void reader.cancel().catch(() => undefined);
  };
  if (signal) {
    if (signal.aborted) {
      void reader.cancel().catch(() => undefined);
      throw new DOMException('SSE stream aborted', 'AbortError');
    }
    signal.addEventListener('abort', onAbort, { once: true });
  }
  const onMessage = (message: SseMessage) => {
    try {
      const parsed = JSON.parse(message.data) as T;
      if (message.event && !parsed.type) parsed.type = message.event;
      if (message.id && typeof parsed.sequence !== 'number') {
        const parsedSeq = Number(message.id);
        if (Number.isInteger(parsedSeq) && parsedSeq >= 0) {
          parsed.sequence = parsedSeq;
        }
      }
      onEvent(parsed);
    } catch (error) {
      onEvent({ type: 'malformed_sse_json', metadata: { error: error instanceof Error ? error.message : String(error), raw: message.data } } as unknown as T);
    }
  };

  try {
    while (true) {
      if (signal?.aborted) throw new DOMException('SSE stream aborted', 'AbortError');
      const { done, value } = await reader.read();
      if (signal?.aborted) throw new DOMException('SSE stream aborted', 'AbortError');
      if (done) break;
      const decoded = decoder.decode(value, { stream: true });
      const normalized = normalizeSseChunk(decoded, carryCr);
      carryCr = normalized.carryCr;
      buffer += normalized.text;
      buffer = parseSseChunk(buffer, onMessage);
    }
    const tail = decoder.decode();
    const normalizedTail = normalizeSseChunk(tail, carryCr);
    buffer += normalizedTail.text + (normalizedTail.carryCr ? '\n' : '');
    parseSseChunk(`${buffer}\n\n`, onMessage);
  } finally {
    signal?.removeEventListener('abort', onAbort);
  }
}
