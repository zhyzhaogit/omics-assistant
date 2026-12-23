import {
  buildApiPath,
  jsonHeaders,
  readJson,
  requireArray,
  requireOk,
  type FusionHttpClient,
} from './http';
import type {
  ApiCompactSessionResponse,
  ApiEventsPage,
  ApiFile,
  ApiFollowUpSuggestion,
  ApiLoadExampleResponse,
  ApiMessageFeedback,
  ApiPlanStep,
  ApiSessionNote,
  ApiSessionProjection,
  ApiTrace,
  OpenApiCompactSessionRequest,
  OpenApiCreateChatSessionRequest,
  OpenApiDuplicateSessionRequest,
  OpenApiForkSessionRequest,
  OpenApiLoadExampleRequest,
  OpenApiMessageFeedbackRequest,
  OpenApiSessionNoteUpdateRequest,
  OpenApiUpdateChatSessionRequest,
  SessionDetail,
  SessionSummary,
} from './types';

export function createSessionsApi(http: FusionHttpClient) {
  return {
    async listSessions(): Promise<SessionSummary[]> {
      const response = await requireOk(
        await http.fetch(http.url(buildApiPath('/api/v1/sessions'))),
        'Session list',
      );
      return requireArray<SessionSummary>(await readJson(response), 'sessions');
    },

    async createSession(projectId?: string): Promise<SessionDetail> {
      const body: OpenApiCreateChatSessionRequest = projectId ? { project_id: projectId } : {};
      const response = await requireOk(
        await http.fetch(http.url(buildApiPath('/api/v1/sessions')), {
          method: 'POST',
          headers: jsonHeaders,
          body: JSON.stringify(body),
        }),
        'Session create',
      );
      return (await readJson(response)) as unknown as SessionDetail;
    },

    async getSession(sessionId: string): Promise<SessionDetail> {
      const response = await requireOk(
        await http.fetch(
          http.url(buildApiPath('/api/v1/sessions/{session_id}', { session_id: sessionId })),
        ),
        'Session load',
      );
      return (await readJson(response)) as unknown as SessionDetail;
    },

    async getProjection(sessionId: string): Promise<ApiSessionProjection> {
      const response = await requireOk(
        await http.fetch(
          http.url(
            buildApiPath('/api/v1/sessions/{session_id}/projection', { session_id: sessionId }),
          ),
        ),
        'Session projection load',
      );
      return (await readJson(response)) as unknown as ApiSessionProjection;
    },

    async updateSession(sessionId: string, title: string): Promise<SessionSummary> {
      const body: OpenApiUpdateChatSessionRequest = { title };
      const response = await requireOk(
        await http.fetch(
          http.url(buildApiPath('/api/v1/sessions/{session_id}', { session_id: sessionId })),
          {
            method: 'PATCH',
            headers: jsonHeaders,
            body: JSON.stringify(body),
          },
        ),
        'Session update',
      );
      return (await readJson(response)) as unknown as SessionSummary;
    },

    async deleteSession(sessionId: string): Promise<void> {
      await requireOk(
        await http.fetch(
          http.url(buildApiPath('/api/v1/sessions/{session_id}', { session_id: sessionId })),
          { method: 'DELETE' },
        ),
        'Session delete',
      );
    },

    async listEvents(
      sessionId: string,
      runId?: string,
      afterSequence?: number,
      limit?: number,
      excludeDeltas = true,
    ): Promise<ApiEventsPage> {
      const params = new URLSearchParams();
      if (runId) params.set('run_id', runId);
      if (typeof afterSequence === 'number') params.set('after_sequence', String(afterSequence));
      if (typeof limit === 'number') params.set('limit', String(limit));
      if (excludeDeltas) params.set('exclude_deltas', 'true');
      const query = params.toString();
      const response = await requireOk(
        await http.fetch(
          http.url(
            `${buildApiPath('/api/v1/sessions/{session_id}/events', { session_id: sessionId })}${query ? `?${query}` : ''}`,
          ),
        ),
        'Event list',
      );
      return (await readJson(response)) as unknown as ApiEventsPage;
    },

    async listTraces(sessionId: string): Promise<ApiTrace[]> {
      const response = await requireOk(
        await http.fetch(
          http.url(buildApiPath('/api/v1/sessions/{session_id}/traces', { session_id: sessionId })),
        ),
        'Trace list',
      );
      return requireArray<ApiTrace>(await readJson(response), 'traces');
    },

    async listPlan(sessionId: string): Promise<ApiPlanStep[]> {
      const response = await requireOk(
        await http.fetch(
          http.url(buildApiPath('/api/v1/sessions/{session_id}/plan', { session_id: sessionId })),
        ),
        'Plan load',
      );
      return requireArray<ApiPlanStep>(await readJson(response), 'steps');
    },

    async archiveTask(sessionId: string, taskId: string): Promise<void> {
      await requireOk(
        await http.fetch(
          http.url(
            buildApiPath('/api/v1/sessions/{session_id}/tasks/{task_id}', {
              session_id: sessionId,
              task_id: taskId,
            }),
          ),
          { method: 'DELETE' },
        ),
        'Task archive',
      );
    },

    async loadExampleDataset(
      sessionId: string,
      exampleId = 'rna_seq_mini',
    ): Promise<ApiLoadExampleResponse> {
      const body: OpenApiLoadExampleRequest = { example_id: exampleId };
      const response = await requireOk(
        await http.fetch(
          http.url(
            buildApiPath('/api/v1/sessions/{session_id}/load-example', { session_id: sessionId }),
          ),
          {
            method: 'POST',
            headers: jsonHeaders,
            body: JSON.stringify(body),
          },
        ),
        'Load example dataset',
      );
      const data = await readJson(response);
      return {
        example_id: typeof data.example_id === 'string' ? data.example_id : exampleId,
        files: requireArray<ApiFile>(data, 'files'),
        suggested_prompt:
          typeof data.suggested_prompt === 'string' ? data.suggested_prompt : undefined,
      };
    },

    async compactSession(
      sessionId: string,
      keepRecentMessages?: number,
    ): Promise<ApiCompactSessionResponse> {
      const payload: Partial<OpenApiCompactSessionRequest> = {};
      if (typeof keepRecentMessages === 'number' && Number.isFinite(keepRecentMessages)) {
        payload.keep_recent_messages = Math.max(0, Math.floor(keepRecentMessages));
      }
      const response = await requireOk(
        await http.fetch(
          http.url(buildApiPath('/api/v1/sessions/{session_id}/compact', { session_id: sessionId })),
          {
            method: 'POST',
            headers: jsonHeaders,
            body: JSON.stringify(payload),
          },
        ),
        'Compact session',
      );
      const data = await readJson(response);
      return {
        compacted: Boolean(data.compacted),
        summary: typeof data.summary === 'string' ? data.summary : '',
        compacted_message_count: Number(data.compacted_message_count ?? 0) || 0,
        remaining_message_count: Number(data.remaining_message_count ?? 0) || 0,
        estimated_tokens_before:
          typeof data.estimated_tokens_before === 'number'
            ? data.estimated_tokens_before
            : undefined,
        estimated_tokens_after:
          typeof data.estimated_tokens_after === 'number'
            ? data.estimated_tokens_after
            : undefined,
      };
    },

    async getSessionNote(sessionId: string): Promise<ApiSessionNote> {
      const response = await requireOk(
        await http.fetch(
          http.url(buildApiPath('/api/v1/sessions/{session_id}/notes', { session_id: sessionId })),
        ),
        'Session note load',
      );
      return (await readJson(response)) as unknown as ApiSessionNote;
    },

    async saveSessionNote(sessionId: string, content: string): Promise<ApiSessionNote> {
      const body: OpenApiSessionNoteUpdateRequest = { content };
      const response = await requireOk(
        await http.fetch(
          http.url(buildApiPath('/api/v1/sessions/{session_id}/notes', { session_id: sessionId })),
          {
            method: 'PUT',
            headers: jsonHeaders,
            body: JSON.stringify(body),
          },
        ),
        'Session note save',
      );
      return (await readJson(response)) as unknown as ApiSessionNote;
    },

    saveSessionNoteKeepalive(sessionId: string, content: string): void {
      const body: OpenApiSessionNoteUpdateRequest = { content };
      http.keepalivePut(
        http.url(buildApiPath('/api/v1/sessions/{session_id}/notes', { session_id: sessionId })),
        body,
      );
    },

    async forkSession(
      sessionId: string,
      messageIndex: number,
      title?: string,
    ): Promise<SessionDetail> {
      const body: OpenApiForkSessionRequest = {
        message_index: messageIndex,
        ...(title ? { title } : {}),
      };
      const response = await requireOk(
        await http.fetch(
          http.url(buildApiPath('/api/v1/sessions/{session_id}/fork', { session_id: sessionId })),
          {
            method: 'POST',
            headers: jsonHeaders,
            body: JSON.stringify(body),
          },
        ),
        'Session fork',
      );
      return (await readJson(response)) as unknown as SessionDetail;
    },

    async duplicateSession(sessionId: string, title?: string): Promise<SessionDetail> {
      const body: OpenApiDuplicateSessionRequest = title ? { title } : {};
      const response = await requireOk(
        await http.fetch(
          http.url(
            buildApiPath('/api/v1/sessions/{session_id}/duplicate', { session_id: sessionId }),
          ),
          {
            method: 'POST',
            headers: jsonHeaders,
            body: JSON.stringify(body),
          },
        ),
        'Session duplicate',
      );
      return (await readJson(response)) as unknown as SessionDetail;
    },

    async submitMessageFeedback(
      sessionId: string,
      messageIndex: number,
      rating: 'up' | 'down',
      comment?: string,
    ): Promise<ApiMessageFeedback> {
      const body: OpenApiMessageFeedbackRequest = {
        rating,
        ...(comment?.trim() ? { comment: comment.trim() } : {}),
      };
      const response = await requireOk(
        await http.fetch(
          http.url(
            buildApiPath('/api/v1/sessions/{session_id}/messages/{message_index}/feedback', {
              session_id: sessionId,
              message_index: messageIndex,
            }),
          ),
          {
            method: 'PUT',
            headers: jsonHeaders,
            body: JSON.stringify(body),
          },
        ),
        'Message feedback save',
      );
      return (await readJson(response)) as unknown as ApiMessageFeedback;
    },

    async deleteMessageFeedback(sessionId: string, messageIndex: number): Promise<void> {
      await requireOk(
        await http.fetch(
          http.url(
            buildApiPath('/api/v1/sessions/{session_id}/messages/{message_index}/feedback', {
              session_id: sessionId,
              message_index: messageIndex,
            }),
          ),
          { method: 'DELETE' },
        ),
        'Message feedback clear',
      );
    },

    async getFollowUps(
      sessionId: string,
      lang: 'zh' | 'en' = 'zh',
    ): Promise<ApiFollowUpSuggestion[]> {
      const response = await requireOk(
        await http.fetch(
          http.url(
            `${buildApiPath('/api/v1/sessions/{session_id}/follow-ups', { session_id: sessionId })}?lang=${encodeURIComponent(lang)}`,
          ),
        ),
        'Follow-ups load',
      );
      const data = await readJson(response);
      return Array.isArray(data.follow_ups) ? (data.follow_ups as ApiFollowUpSuggestion[]) : [];
    },
  };
}
