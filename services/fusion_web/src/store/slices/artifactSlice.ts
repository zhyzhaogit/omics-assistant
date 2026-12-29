import type { StateCreator } from 'zustand';
import { fusionClient } from '../../api/fusionClient';
import { resolveArtifactReference } from '../reducers/artifactReducer';
import { useUiStore } from '../uiStore';
import { storeRuntime } from './runtimeContext';
import { type ArtifactPreviewState, type OmicsState, previewErrorMessage, previewToState } from '../storeHelpers';

export interface ArtifactAnchor {
  id: string;
  name: string;
  path: string;
  kind?: string;
  sha256?: string;
}

export type ArtifactSlice = Pick<
  OmicsState,
  | 'artifactAnchors'
  | 'inputFocusNonce'
  | 'addArtifactAnchor'
  | 'removeArtifactAnchor'
  | 'clearArtifactAnchors'
  | 'createReplayLink'
  | 'exportDossier'
  | 'previewCloudFile'
  | 'previewArtifact'
  | 'previewArtifactByName'
  | 'clearArtifactPreview'
  | 'submitScientistSignoff'
>;

export const createArtifactSlice: StateCreator<OmicsState, [], [], ArtifactSlice> = (set, get) => ({
  artifactAnchors: [],
  inputFocusNonce: 0,
  addArtifactAnchor: (anchor) => {
    const normalizedPath = anchor.path.trim() || anchor.name.trim() || anchor.id;
    if (!normalizedPath) return;
    const normalized: ArtifactAnchor = {
      ...anchor,
      path: normalizedPath,
      name: anchor.name.trim() || normalizedPath.split('/').pop() || normalizedPath,
    };
    set((state) => {
      const records = normalizedPath.startsWith('uploads/') ? state.cloudFiles : state.artifacts;
      const file = records.find((item) => item.id === anchor.id && item.path === normalizedPath);
      if (file) normalized.sha256 = file.sha256;
      const exists = state.artifactAnchors.some((item) => item.path === normalized.path);
      return {
        artifactAnchors: exists
          ? state.artifactAnchors.map((item) => (item.path === normalized.path ? { ...item, ...normalized } : item))
          : [...state.artifactAnchors, normalized],
        inputFocusNonce: state.inputFocusNonce + 1,
      };
    });
  },
  removeArtifactAnchor: (path) => {
    set((state) => ({
      artifactAnchors: state.artifactAnchors.filter((item) => item.path !== path),
    }));
  },
  clearArtifactAnchors: () => set({ artifactAnchors: [] }),
  createReplayLink: async () => {
    const sessionId = get().activeSessionId;
    if (!sessionId) return;
    set({ statusText: 'Creating replay', errorMessage: null });
    try {
      const replayUrl = await fusionClient.createReplay(sessionId);
      set({ replayUrl, statusText: 'Replay ready' });
    } catch (error) {
      set({
        statusText: 'Replay needs attention',
        errorMessage: error instanceof Error ? error.message : String(error),
      });
    }
  },
  exportDossier: async (runId?: string) => {
    const sessionId = get().activeSessionId;
    if (!sessionId) return false;
    set({ isExportingDossier: true, statusText: 'Exporting dossier', errorMessage: null });
    try {
      await fusionClient.downloadResearchDossier(sessionId, runId ?? get().governance?.analysis_run_id ?? undefined);
      set({ isExportingDossier: false, statusText: 'Dossier exported' });
      return true;
    } catch (error) {
      set({
        isExportingDossier: false,
        statusText: 'Export needs attention',
        errorMessage: error instanceof Error ? error.message : String(error),
      });
      return false;
    }
  },
  previewCloudFile: async (fileId) => {
    const sessionId = get().activeSessionId;
    const storedFile = get().cloudFiles.find((item) => item.id === fileId);
    if (!sessionId) {
      set({
        artifactPreview: storedFile
          ? { kind: 'text', name: storedFile.filename, content: `${storedFile.filename}\n${storedFile.size}` }
          : { kind: 'text', content: 'Preview unavailable.' },
      });
      return;
    }
    const pendingPreview: ArtifactPreviewState = {
      kind: 'text',
      artifactId: fileId,
      name: storedFile?.filename,
      content: 'Loading preview…',
    };
    set({ artifactPreview: pendingPreview, statusText: 'Loading preview', errorMessage: null });
    try {
      const preview = await fusionClient.previewFile(sessionId, fileId);
      if (get().activeSessionId !== sessionId || get().artifactPreview !== pendingPreview) return;
      set({ artifactPreview: { ...previewToState(preview), artifactId: fileId }, statusText: 'Ready' });
    } catch (error) {
      if (get().activeSessionId !== sessionId || get().artifactPreview !== pendingPreview) return;
      const content = previewErrorMessage(error);
      set({
        artifactPreview: { kind: 'text', artifactId: fileId, name: storedFile?.filename, content },
        statusText: 'Preview needs attention',
        errorMessage: error instanceof Error ? error.message : String(error),
      });
    }
  },
  previewArtifact: async (artifactId) => {
    const sessionId = get().activeSessionId;
    const artifact = get().artifacts.find((item) => item.id === artifactId);
    if (!sessionId) {
      set({
        artifactPreview: artifact
          ? {
              kind: 'text',
              name: artifact.filename,
              content: `${artifact.filename}\n${artifact.size} · ${artifact.generatedAt}`,
            }
          : { kind: 'text', content: 'Preview unavailable.' },
      });
      return;
    }
    const pendingPreview: ArtifactPreviewState = {
      kind: 'text',
      artifactId,
      name: artifact?.filename,
      content: 'Loading preview…',
    };
    set({ artifactPreview: pendingPreview, statusText: 'Loading preview', errorMessage: null });
    try {
      const preview = await fusionClient.previewArtifact(sessionId, artifactId);
      if (get().activeSessionId !== sessionId || get().artifactPreview !== pendingPreview) return;
      set({ artifactPreview: { ...previewToState(preview), artifactId }, statusText: 'Ready' });
    } catch (error) {
      if (get().activeSessionId !== sessionId || get().artifactPreview !== pendingPreview) return;
      const content = previewErrorMessage(error);
      set({
        artifactPreview: { kind: 'text', artifactId, name: artifact?.filename, content },
        statusText: 'Preview needs attention',
        errorMessage: error instanceof Error ? error.message : String(error),
      });
    }
  },
  previewArtifactByName: async (filename, runId) => {
    const { activeSessionId, artifacts, previewArtifact } = get();
    const artifact = resolveArtifactReference(artifacts, filename, runId);
    if (!artifact) return false;
    // Bind the tab at click time. A late response must never reopen a previous session's tab.
    const pending = previewArtifact(artifact.id);
    useUiStore.getState().openDockedTab({
      id: `artifact:${artifact.id}`,
      kind: 'artifact',
      sessionId: activeSessionId,
      artifactId: artifact.id,
      title: artifact.filename,
      path: artifact.path || artifact.filename,
    });
    await pending;
    return true;
  },
  clearArtifactPreview: () => set({ artifactPreview: { kind: 'empty' } }),
  submitScientistSignoff: async (payload) => {
    const sessionId = get().activeSessionId;
    if (!sessionId) return;
    const reportGeneration = storeRuntime.activeReportGeneration;
    const ownsReview = (state: OmicsState) =>
      state.activeSessionId === sessionId &&
      reportGeneration === storeRuntime.activeReportGeneration &&
      (!state.scientificReport || state.scientificReport.run_id === payload.run_id);
    try {
      const res = await fusionClient.submitScientistSignoff(sessionId, payload);
      const responseMatchesRequest =
        res.signoff.run_id === payload.run_id &&
        res.report.run_id === payload.run_id &&
        res.signoff.session_id === sessionId &&
        res.report.session_id === sessionId;
      if (!responseMatchesRequest) {
        throw new Error('Scientist sign-off response identity mismatch.');
      }
      const warnings = res.warnings?.filter((warning) => warning.trim());
      set((state) => {
        if (state.activeSessionId !== sessionId) return {};
        const update: Partial<OmicsState> = {};
        if (warnings?.length && ownsReview(state)) update.errorMessage = warnings.join('\n');
        if (state.governance?.analysis_run_id === res.signoff.run_id) {
          update.governance = { ...state.governance, signoff: res.signoff };
        }
        return update;
      });
      return res;
    } catch (error) {
      set((state) =>
        ownsReview(state) ? { errorMessage: error instanceof Error ? error.message : String(error) } : {},
      );
      throw error;
    }
  },
});
