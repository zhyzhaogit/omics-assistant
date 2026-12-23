import { createFilesArtifactsApi } from './filesArtifactsApi';
import { createGovernanceApi } from './governanceApi';
import {
  ApiStatusError,
  createFusionHttpClient,
  disconnectActiveFusionStream,
} from './http';
import { createPlatformApi } from './platformApi';
import { createProjectsApi } from './projectsApi';
import { createRunsApi } from './runsApi';
import { createSessionsApi } from './sessionsApi';

export { ApiStatusError, disconnectActiveFusionStream };
export * from './types';
export type { ApiPath, ApiSchema } from './http';

type ProjectsApi = ReturnType<typeof createProjectsApi>;
type SessionsApi = ReturnType<typeof createSessionsApi>;
type RunsApi = ReturnType<typeof createRunsApi>;
type FilesArtifactsApi = ReturnType<typeof createFilesArtifactsApi>;
type GovernanceApi = ReturnType<typeof createGovernanceApi>;
type PlatformApi = ReturnType<typeof createPlatformApi>;

export type FusionClientShape = ProjectsApi &
  SessionsApi &
  RunsApi &
  FilesArtifactsApi &
  GovernanceApi &
  PlatformApi & {
    readonly projects: ProjectsApi;
    readonly sessions: SessionsApi;
    readonly runs: RunsApi;
    readonly files: FilesArtifactsApi;
    readonly governance: GovernanceApi;
    readonly platform: PlatformApi;
  };

export interface FusionClient extends FusionClientShape {}

export class FusionClient {
  readonly projects: ProjectsApi;
  readonly sessions: SessionsApi;
  readonly runs: RunsApi;
  readonly files: FilesArtifactsApi;
  readonly governance: GovernanceApi;
  readonly platform: PlatformApi;

  constructor(baseUrl = '') {
    const http = createFusionHttpClient(baseUrl);
    this.projects = createProjectsApi(http);
    this.sessions = createSessionsApi(http);
    this.runs = createRunsApi(http);
    this.files = createFilesArtifactsApi(http);
    this.governance = createGovernanceApi(http);
    this.platform = createPlatformApi(http);

    Object.assign(
      this,
      this.projects,
      this.sessions,
      this.runs,
      this.files,
      this.governance,
      this.platform,
    );
  }
}

export const fusionClient = new FusionClient();
