import type { PackageEcosystem } from '../domain/agentEvents';
import { streamSseResponse } from '../services/sseClient';
import {
  buildApiPath,
  jsonHeaders,
  readJson,
  requireArray,
  requireOk,
  type FusionHttpClient,
} from './http';
import type {
  ApiProject,
  ApiProjectFile,
  ApiProjectOverview,
  ApiProjectPackageInstallRequest,
  ApiProjectPackageInstallResult,
  ApiProjectPackageResetResult,
  ApiProjectPackages,
  ApiStudyPreflightRequest,
  ApiStudyPreflightResponse,
  OpenApiCreateProjectRequest,
  OpenApiProjectPackageInstallRequest,
  OpenApiSaveProjectFileFromSessionRequest,
  OpenApiStudyPreflightRequest,
  OpenApiUpdateProjectRequest,
  ProjectPackageInstallStreamEvent,
  SessionSummary,
} from './types';

export function createProjectsApi(http: FusionHttpClient) {
  return {
    async listProjects(): Promise<ApiProject[]> {
      const response = await requireOk(
        await http.fetch(http.url(buildApiPath('/api/v1/projects'))),
        'Project list',
      );
      return requireArray<ApiProject>(await readJson(response), 'projects');
    },

    async listProjectTasks(projectId: string): Promise<SessionSummary[]> {
      const response = await requireOk(
        await http.fetch(
          http.url(buildApiPath('/api/v1/projects/{project_id}/tasks', { project_id: projectId })),
        ),
        'Project task list',
      );
      return requireArray<SessionSummary>(await readJson(response), 'tasks');
    },

    async createProject(title: string): Promise<ApiProject> {
      const body: OpenApiCreateProjectRequest = { title };
      const response = await requireOk(
        await http.fetch(http.url(buildApiPath('/api/v1/projects')), {
          method: 'POST',
          headers: jsonHeaders,
          body: JSON.stringify(body),
        }),
        'Project create',
      );
      return (await readJson(response)) as unknown as ApiProject;
    },

    async updateProject(projectId: string, title: string, description?: string): Promise<ApiProject> {
      const body: OpenApiUpdateProjectRequest = { title, description };
      const response = await requireOk(
        await http.fetch(
          http.url(buildApiPath('/api/v1/projects/{project_id}', { project_id: projectId })),
          {
            method: 'PATCH',
            headers: jsonHeaders,
            body: JSON.stringify(body),
          },
        ),
        'Project update',
      );
      return (await readJson(response)) as unknown as ApiProject;
    },

    async deleteProject(projectId: string): Promise<void> {
      await requireOk(
        await http.fetch(
          http.url(buildApiPath('/api/v1/projects/{project_id}', { project_id: projectId })),
          { method: 'DELETE' },
        ),
        'Project delete',
      );
    },

    async getProjectOverview(projectId: string): Promise<ApiProjectOverview> {
      const response = await requireOk(
        await http.fetch(
          http.url(buildApiPath('/api/v1/projects/{project_id}/overview', { project_id: projectId })),
        ),
        'Project overview load',
      );
      return (await readJson(response)) as unknown as ApiProjectOverview;
    },

    async getProjectPackages(projectId: string): Promise<ApiProjectPackages> {
      const response = await requireOk(
        await http.fetch(
          http.url(buildApiPath('/api/v1/projects/{project_id}/packages', { project_id: projectId })),
        ),
        'Project packages load',
      );
      return (await readJson(response)) as unknown as ApiProjectPackages;
    },

    async installProjectPackages(
      projectId: string,
      request: ApiProjectPackageInstallRequest,
    ): Promise<ApiProjectPackageInstallResult> {
      const payload: Partial<OpenApiProjectPackageInstallRequest> &
        Pick<OpenApiProjectPackageInstallRequest, 'ecosystem' | 'packages'> = {
        ecosystem: request.ecosystem,
        packages: request.packages,
        ...(request.source ? { source: request.source } : {}),
        ...(typeof request.timeout_seconds === 'number'
          ? { timeout_seconds: request.timeout_seconds }
          : {}),
      };
      const response = await requireOk(
        await http.fetch(
          http.url(buildApiPath('/api/v1/projects/{project_id}/packages', { project_id: projectId })),
          {
            method: 'POST',
            headers: jsonHeaders,
            body: JSON.stringify(payload),
          },
        ),
        'Project packages install',
      );
      return (await readJson(response)) as unknown as ApiProjectPackageInstallResult;
    },

    async streamInstallProjectPackages(
      projectId: string,
      request: ApiProjectPackageInstallRequest,
      callbacks: {
        onEvent: (event: ProjectPackageInstallStreamEvent) => void;
        signal?: AbortSignal;
      },
    ): Promise<void> {
      const payload: Partial<OpenApiProjectPackageInstallRequest> &
        Pick<OpenApiProjectPackageInstallRequest, 'ecosystem' | 'packages'> = {
        ecosystem: request.ecosystem,
        packages: request.packages,
        ...(request.source ? { source: request.source } : {}),
        ...(typeof request.timeout_seconds === 'number'
          ? { timeout_seconds: request.timeout_seconds }
          : {}),
      };
      const response = await requireOk(
        await http.fetch(
          http.url(
            buildApiPath('/api/v1/projects/{project_id}/packages/stream', { project_id: projectId }),
          ),
          {
            method: 'POST',
            headers: { ...jsonHeaders, Accept: 'text/event-stream' },
            body: JSON.stringify(payload),
            signal: callbacks.signal,
          },
        ),
        'Project packages install',
      );
      await streamSseResponse<ProjectPackageInstallStreamEvent>(
        response,
        callbacks.onEvent,
        callbacks.signal,
      );
    },

    async resetProjectPackages(
      projectId: string,
      ecosystem: 'all' | PackageEcosystem = 'all',
    ): Promise<ApiProjectPackageResetResult> {
      const params = new URLSearchParams({ ecosystem });
      const response = await requireOk(
        await http.fetch(
          http.url(
            `${buildApiPath('/api/v1/projects/{project_id}/packages', { project_id: projectId })}?${params.toString()}`,
          ),
          { method: 'DELETE' },
        ),
        'Project packages reset',
      );
      return (await readJson(response)) as unknown as ApiProjectPackageResetResult;
    },

    async listProjectFiles(
      projectId: string,
      category?: 'uploads' | 'results',
    ): Promise<ApiProjectFile[]> {
      const query = category ? `?category=${encodeURIComponent(category)}` : '';
      const response = await requireOk(
        await http.fetch(
          http.url(
            `${buildApiPath('/api/v1/projects/{project_id}/files', { project_id: projectId })}${query}`,
          ),
        ),
        'Project files load',
      );
      const data = await readJson(response);
      return Array.isArray(data.files) ? (data.files as ApiProjectFile[]) : [];
    },

    async uploadProjectFile(
      projectId: string,
      file: File,
      category: 'uploads' | 'results' = 'uploads',
      overwrite = false,
    ): Promise<ApiProjectFile> {
      const params = new URLSearchParams({
        filename: file.name,
        category,
        overwrite: String(overwrite),
      });
      const response = await requireOk(
        await http.fetch(
          http.url(
            `${buildApiPath('/api/v1/projects/{project_id}/files/upload', { project_id: projectId })}?${params.toString()}`,
          ),
          {
            method: 'POST',
            headers: { 'Content-Type': file.type || 'application/octet-stream' },
            body: file,
          },
        ),
        'Project file upload',
      );
      return (await readJson(response)) as unknown as ApiProjectFile;
    },

    async saveSessionItemToProject(
      projectId: string,
      payload: {
        session_id: string;
        item_id: string;
        source_kind: 'file' | 'artifact';
        category?: 'uploads' | 'results';
        overwrite?: boolean;
      },
    ): Promise<ApiProjectFile> {
      const body: Partial<OpenApiSaveProjectFileFromSessionRequest> &
        Pick<OpenApiSaveProjectFileFromSessionRequest, 'session_id' | 'item_id' | 'source_kind'> =
        payload;
      const response = await requireOk(
        await http.fetch(
          http.url(
            buildApiPath('/api/v1/projects/{project_id}/files/save-from-session', {
              project_id: projectId,
            }),
          ),
          {
            method: 'POST',
            headers: jsonHeaders,
            body: JSON.stringify(body),
          },
        ),
        'Save to project',
      );
      return (await readJson(response)) as unknown as ApiProjectFile;
    },

    async deleteProjectFile(projectId: string, fileId: string): Promise<void> {
      await requireOk(
        await http.fetch(
          http.url(
            buildApiPath('/api/v1/projects/{project_id}/files/{file_id}', {
              project_id: projectId,
              file_id: fileId,
            }),
          ),
          { method: 'DELETE' },
        ),
        'Project file delete',
      );
    },

    projectFileContentUrl(projectId: string, fileId: string, inline = false): string {
      return http.url(
        `${buildApiPath('/api/v1/projects/{project_id}/files/{file_id}/content', {
          project_id: projectId,
          file_id: fileId,
        })}${inline ? '?inline=true' : ''}`,
      );
    },

    async runStudyPreflight(
      projectId: string,
      payload: ApiStudyPreflightRequest,
    ): Promise<ApiStudyPreflightResponse> {
      const body: OpenApiStudyPreflightRequest = payload as unknown as OpenApiStudyPreflightRequest;
      const response = await requireOk(
        await http.fetch(
          http.url(
            buildApiPath('/api/v1/projects/{project_id}/study-preflight', { project_id: projectId }),
          ),
          {
            method: 'POST',
            headers: jsonHeaders,
            body: JSON.stringify(body),
          },
        ),
        'Study preflight',
      );
      return (await readJson(response)) as unknown as ApiStudyPreflightResponse;
    },
  };
}
