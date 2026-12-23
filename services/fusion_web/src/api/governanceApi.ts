import type { ScientificReportState } from '../domain/agentEvents';
import {
  buildApiPath,
  encodePathPart,
  jsonHeaders,
  readJson,
  requireArray,
  requireOk,
  type FusionHttpClient,
} from './http';
import type {
  ApiFinalizeGovernanceResponse,
  ApiReplaySummary,
  ApiScientificMemory,
  OpenApiApproveScientificMemoryRequest,
  OpenApiCreateProjectMemoryRequest,
  OpenApiScientistSignoffRequest,
  ScientistSignoffResponse,
  ValidationPrimersResponse,
} from './types';

export function createGovernanceApi(http: FusionHttpClient) {
  return {
    async createReplay(sessionId: string): Promise<string> {
      const response = await requireOk(
        await http.fetch(
          http.url(buildApiPath('/api/v1/sessions/{session_id}/replay', { session_id: sessionId })),
          { method: 'POST', headers: jsonHeaders },
        ),
        'Replay create',
      );
      const payload = await readJson(response);
      const viewUrl = typeof payload.view_url === 'string' ? payload.view_url.trim() : '';
      if (viewUrl) return viewUrl;
      const shareId = String(payload.id ?? '');
      if (!shareId) throw new Error('Replay create failed: missing share id');
      return `/replay/${encodePathPart(shareId)}/view`;
    },

    async listReplays(sessionId: string): Promise<ApiReplaySummary[]> {
      const response = await requireOk(
        await http.fetch(
          http.url(buildApiPath('/api/v1/sessions/{session_id}/replays', { session_id: sessionId })),
        ),
        'Replay list',
      );
      return requireArray<ApiReplaySummary>(await readJson(response), 'replays');
    },

    async revokeReplay(shareId: string): Promise<void> {
      await requireOk(
        await http.fetch(
          http.url(buildApiPath('/api/v1/replays/{share_id}', { share_id: shareId })),
          { method: 'DELETE' },
        ),
        'Replay revoke',
      );
    },

    async finalizeGovernance(sessionId: string): Promise<ApiFinalizeGovernanceResponse> {
      const response = await requireOk(
        await http.fetch(
          http.url(
            buildApiPath('/api/v1/sessions/{session_id}/governance/finalize', {
              session_id: sessionId,
            }),
          ),
          { method: 'POST', headers: jsonHeaders },
        ),
        'Governance finalize',
      );
      const payload = await readJson(response);
      return {
        status: typeof payload.status === 'string' ? payload.status : 'ok',
        session_id: typeof payload.session_id === 'string' ? payload.session_id : sessionId,
      };
    },

    async getScientificReport(sessionId: string, runId?: string): Promise<ScientificReportState> {
      const query = runId ? `?run_id=${encodeURIComponent(runId)}` : '';
      const response = await requireOk(
        await http.fetch(
          http.url(
            `${buildApiPath('/api/v1/sessions/{session_id}/scientific-report', { session_id: sessionId })}${query}`,
          ),
        ),
        'Scientific report load',
      );
      return (await readJson(response)).report as ScientificReportState;
    },

    async submitScientistSignoff(
      sessionId: string,
      payload: {
        run_id: string;
        signer_name: string;
        signer_role?: string;
        decision?: string;
        review_notes?: string;
      },
    ): Promise<ScientistSignoffResponse> {
      const body: Partial<OpenApiScientistSignoffRequest> &
        Pick<OpenApiScientistSignoffRequest, 'run_id' | 'signer_name'> = payload;
      const response = await requireOk(
        await http.fetch(
          http.url(buildApiPath('/api/v1/sessions/{session_id}/signoff', { session_id: sessionId })),
          {
            method: 'POST',
            headers: jsonHeaders,
            body: JSON.stringify(body),
          },
        ),
        'Scientist sign-off submission',
      );
      return (await readJson(response)) as unknown as ScientistSignoffResponse;
    },

    async exportResearchDossier(sessionId: string, runId?: string): Promise<Blob> {
      const query = runId ? `?run_id=${encodeURIComponent(runId)}` : '';
      const response = await requireOk(
        await http.fetch(
          http.url(
            `${buildApiPath('/api/v1/sessions/{session_id}/export-dossier', { session_id: sessionId })}${query}`,
          ),
        ),
        'Scientific dossier export',
      );
      return await response.blob();
    },

    async downloadResearchDossier(sessionId: string, runId?: string): Promise<void> {
      const blob = await this.exportResearchDossier(sessionId, runId);
      const downloadUrl = window.URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = downloadUrl;
      link.download = `omics-assistant-research-dossier-${sessionId}.zip`;
      document.body.appendChild(link);
      link.click();
      window.URL.revokeObjectURL(downloadUrl);
      link.remove();
    },

    async getValidationPrimers(sessionId: string, gene?: string): Promise<ValidationPrimersResponse> {
      const query = gene ? `?gene=${encodeURIComponent(gene)}` : '';
      const response = await requireOk(
        await http.fetch(
          http.url(
            `${buildApiPath('/api/v1/sessions/{session_id}/bio/validation-primers', { session_id: sessionId })}${query}`,
          ),
        ),
        'Validation primers query',
      );
      return (await readJson(response)) as unknown as ValidationPrimersResponse;
    },

    async saveSessionContract(
      sessionId: string,
      contract: Record<string, unknown>,
    ): Promise<Record<string, unknown>> {
      const response = await requireOk(
        await http.fetch(
          http.url(
            buildApiPath('/api/v1/sessions/{session_id}/contract', { session_id: sessionId }),
          ),
          {
            method: 'POST',
            headers: jsonHeaders,
            body: JSON.stringify(contract),
          },
        ),
        'Session contract save',
      );
      return (await readJson(response)) as Record<string, unknown>;
    },

    async listProjectMemories(
      projectId: string,
      includeGlobal = true,
    ): Promise<ApiScientificMemory[]> {
      const response = await requireOk(
        await http.fetch(
          http.url(
            `${buildApiPath('/api/v1/projects/{project_id}/memories', { project_id: projectId })}?include_global=${String(includeGlobal)}`,
          ),
        ),
        'Project memories load',
      );
      const data = await readJson(response);
      return Array.isArray(data.memories) ? (data.memories as ApiScientificMemory[]) : [];
    },

    async listSessionMemories(sessionId: string): Promise<ApiScientificMemory[]> {
      const response = await requireOk(
        await http.fetch(
          http.url(
            buildApiPath('/api/v1/sessions/{session_id}/memories', { session_id: sessionId }),
          ),
        ),
        'Session memories load',
      );
      const data = await readJson(response);
      return Array.isArray(data.memories) ? (data.memories as ApiScientificMemory[]) : [];
    },

    async createProjectMemory(
      projectId: string,
      payload: {
        statement: string;
        memory_type?: 'semantic' | 'procedural' | 'episodic';
        source?: string;
        organism?: string;
        assay?: string;
        condition?: string;
      },
    ): Promise<ApiScientificMemory> {
      const body: Partial<OpenApiCreateProjectMemoryRequest> &
        Pick<OpenApiCreateProjectMemoryRequest, 'statement'> = payload;
      const response = await requireOk(
        await http.fetch(
          http.url(
            buildApiPath('/api/v1/projects/{project_id}/memories', { project_id: projectId }),
          ),
          {
            method: 'POST',
            headers: jsonHeaders,
            body: JSON.stringify(body),
          },
        ),
        'Memory create',
      );
      return (await readJson(response)).memory as ApiScientificMemory;
    },

    async approveMemory(memoryId: string, generalizable = false): Promise<ApiScientificMemory> {
      const body: OpenApiApproveScientificMemoryRequest = { generalizable };
      const response = await requireOk(
        await http.fetch(
          http.url(buildApiPath('/api/v1/memories/{memory_id}/approve', { memory_id: memoryId })),
          {
            method: 'POST',
            headers: jsonHeaders,
            body: JSON.stringify(body),
          },
        ),
        'Memory approve',
      );
      return (await readJson(response)).memory as ApiScientificMemory;
    },
  };
}
