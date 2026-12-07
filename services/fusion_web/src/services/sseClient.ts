export interface SseMessage {
  event?: string;
  data: string;
  id?: string;
  retry?: number;
}

export function parseSseChunk(buffer: string, onMessage: (message: SseMessage) => void): string {
  const blocks = buffer.split('\n\n');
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
      buffer += decoder.decode(value, { stream: true });
      buffer = parseSseChunk(buffer, onMessage);
    }
    buffer += decoder.decode();
    parseSseChunk(`${buffer}\n\n`, onMessage);
  } finally {
    signal?.removeEventListener('abort', onAbort);
  }
}
