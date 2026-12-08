import { create } from 'zustand';

export type ToastVariant = 'success' | 'error' | 'info';

export interface ToastItem {
  id: string;
  message: string;
  variant: ToastVariant;
}

export interface DialogRequest {
  kind: 'confirm' | 'prompt';
  title: string;
  message?: string;
  defaultValue?: string;
  placeholder?: string;
  confirmLabel?: string;
  destructive?: boolean;
  onConfirm: (value?: string) => void;
}

export type RightWorkspaceTab = 'files' | 'plan';

interface UiStoreState {
  leftSidebarCollapsed: boolean;
  rightSidebarCollapsed: boolean;
  isFocusMode: boolean;
  rightTab: RightWorkspaceTab;
  isScientificReportOpen: boolean;
  scientificReportRunId: string | undefined;
  isMobileNavOpen: boolean;
  isMobileWorkspaceOpen: boolean;
  sessionSearchQuery: string;
  toasts: ToastItem[];
  dialog: DialogRequest | null;
  toggleLeftSidebar: () => void;
  setLeftSidebarCollapsed: (collapsed: boolean) => void;
  toggleRightSidebar: () => void;
  setRightSidebarCollapsed: (collapsed: boolean) => void;
  toggleFocusMode: () => void;
  setFocusMode: (focusMode: boolean) => void;
  setRightTab: (tab: RightWorkspaceTab) => void;
  openScientificReport: (runId?: string) => void;
  closeScientificReport: () => void;
  setMobileNavOpen: (open: boolean) => void;
  setMobileWorkspaceOpen: (open: boolean) => void;
  setSessionSearchQuery: (query: string) => void;
  pushToast: (message: string, variant?: ToastVariant) => void;
  dismissToast: (id: string) => void;
  openDialog: (dialog: DialogRequest) => void;
  closeDialog: () => void;
}

let toastSeq = 0;

export const useUiStore = create<UiStoreState>((set) => ({
  leftSidebarCollapsed: false,
  rightSidebarCollapsed: false,
  isFocusMode: false,
  rightTab: 'files',
  isScientificReportOpen: false,
  scientificReportRunId: undefined,
  isMobileNavOpen: false,
  isMobileWorkspaceOpen: false,
  sessionSearchQuery: '',
  toasts: [],
  dialog: null,
  toggleLeftSidebar: () =>
    set((state) =>
      state.isFocusMode
        ? { isFocusMode: false, leftSidebarCollapsed: false }
        : { leftSidebarCollapsed: !state.leftSidebarCollapsed },
    ),
  setLeftSidebarCollapsed: (collapsed) => set({ leftSidebarCollapsed: collapsed }),
  toggleRightSidebar: () =>
    set((state) =>
      state.isFocusMode
        ? { isFocusMode: false, rightSidebarCollapsed: false }
        : { rightSidebarCollapsed: !state.rightSidebarCollapsed },
    ),
  setRightSidebarCollapsed: (collapsed) => set({ rightSidebarCollapsed: collapsed }),
  toggleFocusMode: () =>
    set((state) => {
      const next = !state.isFocusMode;
      return next
        ? { isFocusMode: true, isMobileNavOpen: false, isMobileWorkspaceOpen: false }
        : { isFocusMode: false };
    }),
  setFocusMode: (focusMode) =>
    set(
      focusMode
        ? { isFocusMode: true, isMobileNavOpen: false, isMobileWorkspaceOpen: false }
        : { isFocusMode: false },
    ),
  setRightTab: (rightTab) => set({ rightTab }),
  openScientificReport: (runId) =>
    set({
      isScientificReportOpen: true,
      scientificReportRunId: runId,
      rightSidebarCollapsed: false,
    }),
  closeScientificReport: () =>
    set({
      isScientificReportOpen: false,
      scientificReportRunId: undefined,
    }),
  setMobileNavOpen: (isMobileNavOpen) => set({ isMobileNavOpen }),
  setMobileWorkspaceOpen: (isMobileWorkspaceOpen) => set({ isMobileWorkspaceOpen }),
  setSessionSearchQuery: (query) => set({ sessionSearchQuery: query }),
  pushToast: (message, variant = 'info') => {
    const id = `toast-${Date.now()}-${++toastSeq}`;
    set((state) => ({
      toasts: [...state.toasts.slice(-3), { id, message, variant }],
    }));
    if (typeof window !== 'undefined') {
      window.setTimeout(() => {
        set((state) => ({ toasts: state.toasts.filter((t) => t.id !== id) }));
      }, 3600);
    }
  },
  dismissToast: (id) => set((state) => ({ toasts: state.toasts.filter((t) => t.id !== id) })),
  openDialog: (dialog) => set({ dialog }),
  closeDialog: () => set({ dialog: null }),
}));
