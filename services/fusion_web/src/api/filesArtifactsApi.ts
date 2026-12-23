import {
  buildApiPath,
  jsonHeaders,
  readJson,
  requireArray,
  requireOk,
  type FusionHttpClient,
} from './http';
import type {
  ApiFile,
  ApiTabularSliceResponse,
  ArtifactPreview,
  ArtifactTreeNode,
  OpenApiImportProjectFileRequest,
} from './types';

export function createFilesArtifactsApi(http: FusionHttpClient) {
  return {
    async listFiles(sessionId: string): Promise<ApiFile[]> {
      const response = await requireOk(
        await http.fetch(
          http.url(buildApiPath('/api/v1/sessions/{session_id}/files', { session_id: sessionId })),
        ),
        'File list',
      );
      return requireArray<ApiFile>(await readJson(response), 'files');
    },

    async uploadFile(sessionId: string, file: File): Promise<ApiFile> {
      const params = new URLSearchParams({ filename: file.name, overwrite: 'true' });
      const response = await requireOk(
        await http.fetch(
          http.url(
            `${buildApiPath('/api/v1/sessions/{session_id}/files/upload', { session_id: sessionId })}?${params.toString()}`,
          ),
          {
            method: 'POST',
            headers: { 'Content-Type': file.type || 'application/octet-stream' },
            body: file,
          },
        ),
        'File upload',
      );
      return (await readJson(response)) as unknown as ApiFile;
    },

    async deleteFile(sessionId: string, fileId: string): Promise<void> {
      await requireOk(
        await http.fetch(
          http.url(
            buildApiPath('/api/v1/sessions/{session_id}/files/{file_id}', {
              session_id: sessionId,
              file_id: fileId,
            }),
          ),
          { method: 'DELETE' },
        ),
        'File delete',
      );
    },

    async previewFile(sessionId: string, fileId: string): Promise<ArtifactPreview> {
      const response = await requireOk(
        await http.fetch(
          http.url(
            buildApiPath('/api/v1/sessions/{session_id}/files/{file_id}/preview', {
              session_id: sessionId,
              file_id: fileId,
            }),
          ),
        ),
        'File preview',
      );
      return (await readJson(response)) as ArtifactPreview;
    },

    fileContentUrl(sessionId: string, fileId: string): string {
      return http.url(
        buildApiPath('/api/v1/sessions/{session_id}/files/{file_id}/content', {
          session_id: sessionId,
          file_id: fileId,
        }),
      );
    },

    async importProjectFileToSession(
      sessionId: string,
      projectFileId: string,
      overwrite = false,
    ): Promise<ApiFile> {
      const body: OpenApiImportProjectFileRequest = {
        project_file_id: projectFileId,
        overwrite,
      };
      const response = await requireOk(
        await http.fetch(
          http.url(
            buildApiPath('/api/v1/sessions/{session_id}/files/import-from-project', {
              session_id: sessionId,
            }),
          ),
          {
            method: 'POST',
            headers: jsonHeaders,
            body: JSON.stringify(body),
          },
        ),
        'Import from project',
      );
      return (await readJson(response)) as unknown as ApiFile;
    },

    async listArtifacts(sessionId: string): Promise<ApiFile[]> {
      const response = await requireOk(
        await http.fetch(
          http.url(
            buildApiPath('/api/v1/sessions/{session_id}/artifacts', { session_id: sessionId }),
          ),
        ),
        'Artifact list',
      );
      return requireArray<ApiFile>(await readJson(response), 'artifacts');
    },

    async getArtifactTree(sessionId: string): Promise<ArtifactTreeNode[]> {
      const response = await requireOk(
        await http.fetch(
          http.url(
            buildApiPath('/api/v1/sessions/{session_id}/artifacts/tree', { session_id: sessionId }),
          ),
        ),
        'Artifact tree load',
      );
      return requireArray<ArtifactTreeNode>(await readJson(response), 'tree');
    },

    async previewArtifact(sessionId: string, artifactId: string): Promise<ArtifactPreview> {
      const response = await requireOk(
        await http.fetch(
          http.url(
            buildApiPath('/api/v1/sessions/{session_id}/artifacts/{artifact_id}/preview', {
              session_id: sessionId,
              artifact_id: artifactId,
            }),
          ),
        ),
        'Artifact preview',
      );
      return (await readJson(response)) as ArtifactPreview;
    },

    artifactContentUrl(sessionId: string, artifactId: string): string {
      return http.url(
        buildApiPath('/api/v1/sessions/{session_id}/artifacts/{artifact_id}/content', {
          session_id: sessionId,
          artifact_id: artifactId,
        }),
      );
    },

    async deleteArtifact(sessionId: string, artifactId: string): Promise<void> {
      await requireOk(
        await http.fetch(
          http.url(
            buildApiPath('/api/v1/sessions/{session_id}/artifacts/{artifact_id}', {
              session_id: sessionId,
              artifact_id: artifactId,
            }),
          ),
          { method: 'DELETE' },
        ),
        'Artifact delete',
      );
    },

    async queryTabularData(
      sessionId: string,
      targetId: string,
      kind: 'artifact' | 'file',
      params: {
        offset?: number;
        limit?: number;
        sort_by?: string;
        sort_dir?: 'asc' | 'desc';
        q?: string;
      } = {},
    ): Promise<ApiTabularSliceResponse> {
      const sp = new URLSearchParams();
      if (typeof params.offset === 'number') sp.set('offset', String(params.offset));
      if (typeof params.limit === 'number') sp.set('limit', String(params.limit));
      if (params.sort_by) sp.set('sort_by', params.sort_by);
      if (params.sort_dir) sp.set('sort_dir', params.sort_dir);
      if (params.q) sp.set('q', params.q);
      const qs = sp.toString();
      const basePath =
        kind === 'file'
          ? buildApiPath('/api/v1/sessions/{session_id}/files/{file_id}/table', {
              session_id: sessionId,
              file_id: targetId,
            })
          : buildApiPath('/api/v1/sessions/{session_id}/artifacts/{artifact_id}/table', {
              session_id: sessionId,
              artifact_id: targetId,
            });
      const response = await requireOk(
        await http.fetch(http.url(`${basePath}${qs ? `?${qs}` : ''}`)),
        'Tabular slice query',
      );
      return (await readJson(response)) as unknown as ApiTabularSliceResponse;
    },
  };
}
