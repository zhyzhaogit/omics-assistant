import { describe, expect, it } from 'vitest';
import { buildApiPath } from './http';

describe('buildApiPath', () => {
  it('returns static OpenAPI templates unchanged', () => {
    expect(buildApiPath('/api/v1/sessions')).toBe('/api/v1/sessions');
    expect(buildApiPath('/api/v1/projects')).toBe('/api/v1/projects');
  });

  it('encodes path parameters safely', () => {
    expect(
      buildApiPath('/api/v1/sessions/{session_id}/runs/{run_id}/cancel', {
        session_id: 'sess/1 2',
        run_id: 'run#9',
      }),
    ).toBe('/api/v1/sessions/sess%2F1%202/runs/run%239/cancel');
  });

  it('throws when a required path parameter is empty', () => {
    expect(() =>
      buildApiPath('/api/v1/sessions/{session_id}', {
        session_id: '',
      }),
    ).toThrow(/Missing required API path parameter "session_id"/);
  });
});
