import { fusionClient, type SessionDetail } from '../../api/fusionClient';
import type { ChatMessage } from '../storeHelpers';
import type { ArtifactAnchor } from './artifactSlice';
import type { OmicsStoreState as BaseOmicsStoreState } from './planSlice';

export const STOP_CONFIRMATION_STATUS_TEXT = '正在停止，等待执行结束确认';

export interface OmicsStoreState extends BaseOmicsStoreState {
  isStoppingRun: boolean;
  loadedSessionId: string | null;
}

export type StoreGet = () => OmicsStoreState;
export type StoreSet = (
  partial: Partial<OmicsStoreState> | ((state: OmicsStoreState) => Partial<OmicsStoreState>),
) => void;

export function isAwaitingStopConfirmation(state: {
  isStreaming: boolean;
  statusText: string;
  isStoppingRun?: boolean;
}): boolean {
  return state.isStreaming && (state.isStoppingRun === true || state.statusText === STOP_CONFIRMATION_STATUS_TEXT);
}

export interface InFlightUpload {
  projectId: string;
  streamGeneration: number;
  promise: Promise<boolean>;
}

export const storeRuntime = {
  composerPrefillNonce: 0,
  inFlightHydration: null as Promise<void> | null,
  inFlightUploads: new Set<InFlightUpload>(),
  uploadSessionCreations: new Map<string, Promise<SessionDetail>>(),
  activeHydrationGeneration: 0,
  activeWorkspaceHydrationGeneration: 0,
  activeSessionLoadGeneration: 0,
  inFlightSwitchSession: null as { sessionId: string; generation: number } | null,
  activeReportGeneration: 0,
  activeStreamGeneration: 0,
  activeStreamTarget: null as { sessionId: string; runId: string | null; generation: number } | null,
};

export function isSwitchingSession(sessionId: string): boolean {
  return (
    storeRuntime.inFlightSwitchSession !== null &&
    storeRuntime.inFlightSwitchSession.sessionId === sessionId &&
    storeRuntime.inFlightSwitchSession.generation === storeRuntime.activeSessionLoadGeneration
  );
}

export function readUrlRouteScope(): { projectId: string | null; sessionId: string | null } {
  if (typeof window === 'undefined') return { projectId: null, sessionId: null };
  const taskMatch = window.location.pathname.match(/^\/app\/projects\/([^/?#]+)\/tasks\/([^/?#]+)/);
  if (taskMatch) {
    try {
      return {
        projectId: decodeURIComponent(taskMatch[1]),
        sessionId: decodeURIComponent(taskMatch[2]),
      };
    } catch {
      return { projectId: null, sessionId: null };
    }
  }
  const projectMatch = window.location.pathname.match(/^\/app\/projects\/([^/?#]+)/);
  if (projectMatch) {
    try {
      return { projectId: decodeURIComponent(projectMatch[1]), sessionId: null };
    } catch {
      return { projectId: null, sessionId: null };
    }
  }
  return { projectId: null, sessionId: null };
}

export function isTaskRouteReady(
  state: OmicsStoreState,
  projectId: string | null | undefined,
  taskId: string | null | undefined,
): boolean {
  if (!taskId) return true;
  return state.activeProjectId === projectId && state.activeSessionId === taskId && state.loadedSessionId === taskId;
}

export function isCurrentTaskReady(state: OmicsStoreState): boolean {
  const route = readUrlRouteScope();
  return isTaskRouteReady(state, route.projectId, route.sessionId);
}

export function buildMessageWithArtifactAnchors(message: string, anchors: ArtifactAnchor[]): string {
  if (anchors.length === 0) return message;
  const anchorLines = anchors.map((anchor) => {
    const kindTag = anchor.kind ? ` (${anchor.kind})` : '';
    return `- ${anchor.name}${kindTag}: \`${anchor.path}\``;
  });
  return `[Referenced Artifacts]\n${anchorLines.join('\n')}\n\n${message}`;
}

export function uploadsForContext(projectId: string, streamGeneration: number): InFlightUpload[] {
  return [...storeRuntime.inFlightUploads].filter(
    (upload) => upload.projectId === projectId && upload.streamGeneration === streamGeneration,
  );
}

export function createSessionForUpload(projectId: string, streamGeneration: number): Promise<SessionDetail> {
  const key = JSON.stringify([projectId, streamGeneration]);
  const existing = storeRuntime.uploadSessionCreations.get(key);
  if (existing) return existing;
  const creation = fusionClient.createSession(projectId).finally(() => {
    if (storeRuntime.uploadSessionCreations.get(key) === creation) {
      storeRuntime.uploadSessionCreations.delete(key);
    }
  });
  storeRuntime.uploadSessionCreations.set(key, creation);
  return creation;
}

export async function waitForUploads(projectId: string, streamGeneration: number): Promise<boolean> {
  while (true) {
    const uploads = uploadsForContext(projectId, streamGeneration);
    if (uploads.length === 0) return true;
    const results = await Promise.all(uploads.map((upload) => upload.promise));
    if (results.some((uploaded) => !uploaded)) return false;
  }
}

export function isAbortError(error: unknown): boolean {
  return (
    (error instanceof Error && error.name === 'AbortError') ||
    (error instanceof DOMException && error.name === 'AbortError')
  );
}

export function finalizeStreamingAssistant(messages: ChatMessage[]): ChatMessage[] {
  const next = [...messages];
  const last = next[next.length - 1];
  if (last?.id === 'streaming-assistant') {
    if (last.content.trim()) {
      next[next.length - 1] = {
        ...last,
        isPending: false,
        pendingLabel: undefined,
      };
    } else {
      next.pop();
    }
  }
  return next;
}
