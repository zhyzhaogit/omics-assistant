import type { ExecutionMode, PlanApprovalAction, StudyDesignContext } from '../domain/agentEvents';
import { streamSseResponse } from '../services/sseClient';
import {
  buildApiPath,
  disconnectActiveFusionStream,
  jsonHeaders,
  readJson,
  registerActiveFusionStream,
  releaseActiveFusionStream,
  requireArray,
  requireOk,
  type FusionHttpClient,
} from './http';
import type {
  ApiAgentEvent,
  ApiCancellation,
  ApiPlanApproval,
  ApiPlanApprovalDecision,
  ApiRun,
  MessageStreamHandler,
  OpenApiChatMessageRequest,
  OpenApiPlanApprovalDecisionRequest,
  RunStreamCallbacks,
} from './types';

export function createRunsApi(http: FusionHttpClient) {
  return {
    async listRuns(sessionId: string): Promise<ApiRun[]> {
      const response = await requireOk(
        await http.fetch(http.url(buildApiPath('/api/v1/sessions/{session_id}/runs', { session_id: sessionId }))),
        'Run list',
      );
      return requireArray<ApiRun>(await readJson(response), 'runs');
    },

    async cancelRun(sessionId: string, runId: string): Promise<ApiCancellation> {
      const response = await requireOk(
        await http.fetch(
          http.url(
            buildApiPath('/api/v1/sessions/{session_id}/runs/{run_id}/cancel', {
              session_id: sessionId,
              run_id: runId,
            }),
          ),
          { method: 'POST' },
        ),
        'Run cancel',
      );
      const receipt = (await readJson(response)) as unknown as ApiCancellation;
      if (
        receipt?.run?.id !== runId ||
        receipt.run.session_id !== sessionId ||
        receipt.accepted !== true ||
        typeof receipt.terminated !== 'boolean' ||
        typeof receipt.namespace_reset !== 'boolean' ||
        receipt.terminated !== (receipt.run.status === 'cancelled')
      ) {
        throw new Error('Invalid cancellation receipt for the requested run.');
      }
      return receipt;
    },

    async getPlanApproval(sessionId: string): Promise<ApiPlanApproval> {
      const response = await requireOk(
        await http.fetch(
          http.url(buildApiPath('/api/v1/sessions/{session_id}/plan-approval', { session_id: sessionId })),
        ),
        'Plan approval load',
      );
      return ((await readJson(response)).approval ?? { status: 'idle' }) as ApiPlanApproval;
    },

    async decidePlanApproval(
      sessionId: string,
      runId: string,
      approvalId: string,
      action: PlanApprovalAction,
      feedback?: string,
    ): Promise<ApiPlanApprovalDecision> {
      const trimmedFeedback = feedback?.trim();
      const payload: OpenApiPlanApprovalDecisionRequest = {
        approval_id: approvalId,
        action,
        ...(trimmedFeedback ? { feedback: trimmedFeedback } : {}),
      };
      const response = await requireOk(
        await http.fetch(
          http.url(
            buildApiPath('/api/v1/sessions/{session_id}/runs/{run_id}/plan-approval', {
              session_id: sessionId,
              run_id: runId,
            }),
          ),
          {
            method: 'POST',
            headers: jsonHeaders,
            body: JSON.stringify(payload),
          },
        ),
        'Plan approval decision',
      );
      return (await readJson(response)) as unknown as ApiPlanApprovalDecision;
    },

    async streamMessage(
      sessionId: string,
      message: string,
      input: string[] | { retryRunId: string },
      onEvent: MessageStreamHandler,
      signal?: AbortSignal,
      designContext?: StudyDesignContext,
      executionMode?: ExecutionMode,
      selectedSkills?: string[],
      modelProfileId?: string | null,
      selectedCustomIds?: Record<string, string>,
    ): Promise<void> {
      const controller = signal ? null : new AbortController();
      const streamSignal = signal ?? controller?.signal;
      if (controller) {
        registerActiveFusionStream(controller);
      }
      let body: Partial<OpenApiChatMessageRequest> & { message: string; files: string[] };
      if (Array.isArray(input)) {
        const customRows = Object.entries(selectedCustomIds ?? {}).filter(
          ([id, rowId]) => id.startsWith('custom:') && selectedSkills?.includes(id) && rowId.trim(),
        );
        body = {
          message,
          files: input,
          ...(designContext
            ? { design_context: designContext as unknown as OpenApiChatMessageRequest['design_context'] }
            : {}),
          ...(executionMode ? { execution_mode: executionMode } : {}),
          ...(selectedSkills && selectedSkills.length > 0 ? { selected_skills: selectedSkills } : {}),
          ...(customRows.length ? { selected_custom_skill_ids: Object.fromEntries(customRows) } : {}),
          ...(modelProfileId ? { model_profile_id: modelProfileId } : {}),
        };
      } else {
        body = { message, files: [], retry_run_id: input.retryRunId };
      }
      try {
        const response = await requireOk(
          await http.fetch(
            http.url(buildApiPath('/api/v1/sessions/{session_id}/messages', { session_id: sessionId })),
            {
              method: 'POST',
              headers: { ...jsonHeaders, Accept: 'text/event-stream' },
              body: JSON.stringify(body),
              signal: streamSignal,
            },
          ),
          'SSE request',
        );
        const runId = response.headers.get('X-Run-Id')?.trim();
        if (runId && !streamSignal?.aborted) onEvent.onRunId?.(runId);
        await streamSseResponse<ApiAgentEvent>(response, onEvent, streamSignal);
      } finally {
        if (controller) releaseActiveFusionStream(controller);
      }
    },

    async streamRunEvents(
      sessionId: string,
      runId: string,
      afterSequence: number,
      callbacks: RunStreamCallbacks,
    ): Promise<void> {
      const safeAfterSequence = Number.isFinite(afterSequence) && afterSequence > 0 ? Math.floor(afterSequence) : 0;
      const controller = callbacks.signal ? null : new AbortController();
      const streamSignal = callbacks.signal ?? controller?.signal;
      if (controller) {
        registerActiveFusionStream(controller);
      }
      const headers: Record<string, string> = { Accept: 'text/event-stream' };
      if (safeAfterSequence > 0) {
        headers['Last-Event-ID'] = String(safeAfterSequence);
      }
      const params = new URLSearchParams({ after_sequence: String(safeAfterSequence) });
      try {
        const response = await requireOk(
          await http.fetch(
            http.url(
              `${buildApiPath('/api/v1/sessions/{session_id}/runs/{run_id}/stream', {
                session_id: sessionId,
                run_id: runId,
              })}?${params.toString()}`,
            ),
            {
              method: 'GET',
              headers,
              signal: streamSignal,
            },
          ),
          'Run SSE stream',
        );
        callbacks.onOpen?.();
        await streamSseResponse<ApiAgentEvent>(response, callbacks.onEvent, streamSignal);
      } finally {
        if (controller) releaseActiveFusionStream(controller);
      }
    },

    disconnectActiveStream(): void {
      disconnectActiveFusionStream();
    },
  };
}
