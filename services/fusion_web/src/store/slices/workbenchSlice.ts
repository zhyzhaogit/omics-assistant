import type { StateCreator } from 'zustand';
import type { Locale } from '../../i18n';
import { fusionClient } from '../../api/fusionClient';
import {
  findStepIdForArtifact,
  mapTemplate,
  persistHasSeenOnboarding,
  persistLocale,
  type PromptTemplate,
} from '../storeHelpers';
import { useUiStore } from '../uiStore';
import { storeRuntime, type OmicsStoreState } from './runtimeContext';

export type WorkbenchSlice = Pick<
  OmicsStoreState,
  | 'setFocusedStepId'
  | 'focusStepForArtifact'
  | 'dismissOnboarding'
  | 'setLocale'
  | 'setExecutionMode'
  | 'toggleLocale'
  | 'setComposerDraft'
  | 'prefillComposer'
  | 'clearComposerPrefill'
  | 'recallPreviousComposerHistory'
  | 'recallNextComposerHistory'
  | 'loadTemplates'
  | 'createCustomTemplate'
  | 'deleteCustomTemplate'
  | 'loadScientificReport'
  | 'clearErrorMessage'
>;

export const createWorkbenchSlice: StateCreator<OmicsStoreState, [], [], WorkbenchSlice> = (set, get) => ({
  setFocusedStepId: (focusedStepId) => set({ focusedStepId }),

  focusStepForArtifact: (artifact) => {
    const matched = findStepIdForArtifact(get().traces, artifact);
    if (matched) {
      set({ focusedStepId: matched });
    }
    return matched;
  },

  dismissOnboarding: () => {
    persistHasSeenOnboarding(true);
    set({ hasSeenOnboarding: true });
  },

  setLocale: (locale) => {
    persistLocale(locale);
    set({ locale });
  },

  setExecutionMode: (executionMode) => set({ executionMode }),

  toggleLocale: () =>
    set((state) => {
      const locale: Locale = state.locale === 'zh' ? 'en' : 'zh';
      persistLocale(locale);
      return { locale };
    }),

  setComposerDraft: (composerDraft) => set({ composerDraft, composerHistoryCursor: null }),

  prefillComposer: (text) => {
    storeRuntime.composerPrefillNonce += 1;
    set({
      composerDraft: text,
      composerPrefill: { text, nonce: storeRuntime.composerPrefillNonce },
      composerHistoryCursor: null,
    });
  },

  clearComposerPrefill: () => set({ composerPrefill: null }),

  recallPreviousComposerHistory: () =>
    set((state) => {
      if (state.composerHistory.length === 0) return {};
      const nextCursor =
        state.composerHistoryCursor === null
          ? state.composerHistory.length - 1
          : Math.max(0, state.composerHistoryCursor - 1);
      return {
        draftBeforeHistory: state.composerHistoryCursor === null ? state.composerDraft : state.draftBeforeHistory,
        composerDraft: state.composerHistory[nextCursor],
        composerHistoryCursor: nextCursor,
      };
    }),

  recallNextComposerHistory: () =>
    set((state) => {
      if (state.composerHistoryCursor === null) return {};
      if (state.composerHistoryCursor >= state.composerHistory.length - 1) {
        return { composerDraft: state.draftBeforeHistory, composerHistoryCursor: null };
      }
      const nextCursor = state.composerHistoryCursor + 1;
      return {
        composerDraft: state.composerHistory[nextCursor],
        composerHistoryCursor: nextCursor,
      };
    }),

  loadTemplates: async () => {
    if (get().isLoadingTemplates) return;
    set({ isLoadingTemplates: true });
    try {
      const apiTemplates = await fusionClient.listTemplates();
      set({
        templates: apiTemplates.map(mapTemplate),
        isLoadingTemplates: false,
      });
    } catch {
      set({ isLoadingTemplates: false });
    }
  },

  createCustomTemplate: async (payload) => {
    const title = payload.title.trim();
    const prompt = payload.prompt.trim();
    const description = payload.description?.trim() ?? '';
    const category = payload.category?.trim() || 'custom';
    if (!title || !prompt) return null;
    try {
      const created = await fusionClient.createTemplate(title, prompt, description, category);
      const createdItem: PromptTemplate = {
        id: created.id,
        title: created.title ?? title,
        description,
        prompt,
        category,
        isBuiltin: false,
      };
      try {
        const refreshed = await fusionClient.listTemplates();
        set({ templates: refreshed.map(mapTemplate) });
      } catch {
        set((state) => ({
          templates: [createdItem, ...state.templates.filter((item) => item.id !== createdItem.id)],
        }));
      }
      useUiStore
        .getState()
        .pushToast(
          get().locale === 'en' ? `Saved template "${createdItem.title}"` : `已保存模板「${createdItem.title}」`,
          'success',
        );
      return createdItem;
    } catch (error) {
      set({ errorMessage: error instanceof Error ? error.message : String(error) });
      useUiStore.getState().pushToast(get().locale === 'en' ? 'Failed to save template' : '保存模板失败', 'error');
      return null;
    }
  },

  deleteCustomTemplate: async (templateId) => {
    const previous = get().templates;
    const target = previous.find((item) => item.id === templateId);
    set((state) => ({
      templates: state.templates.filter((item) => item.id !== templateId),
    }));
    try {
      await fusionClient.deleteTemplate(templateId);
      useUiStore
        .getState()
        .pushToast(
          get().locale === 'en'
            ? `Deleted template "${target?.title ?? templateId}"`
            : `已删除模板「${target?.title ?? templateId}」`,
          'info',
        );
      return true;
    } catch (error) {
      set({
        templates: previous,
        errorMessage: error instanceof Error ? error.message : String(error),
      });
      useUiStore.getState().pushToast(get().locale === 'en' ? 'Failed to delete template' : '删除模板失败', 'error');
      return false;
    }
  },

  loadScientificReport: async (runId) => {
    const sessionId = get().activeSessionId;
    if (!sessionId) return null;
    const generation = ++storeRuntime.activeReportGeneration;
    set({ isLoadingScientificReport: true, scientificReport: null });
    const report = await fusionClient.getScientificReport(sessionId, runId).catch(() => null);
    if (generation !== storeRuntime.activeReportGeneration || get().activeSessionId !== sessionId) return null;
    // Report availability belongs to the viewer, independent of the run's terminal status.
    const matching = report?.session_id === sessionId && (!runId || report.run_id === runId) ? report : null;
    set({ scientificReport: matching, isLoadingScientificReport: false });
    return matching;
  },

  clearErrorMessage: () => set({ errorMessage: null }),
});
