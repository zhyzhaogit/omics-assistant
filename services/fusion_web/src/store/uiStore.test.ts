import { beforeEach, describe, expect, it } from 'vitest';
import { useUiStore } from './uiStore';

describe('useUiStore Phase 1 layout contracts', () => {
  beforeEach(() => {
    useUiStore.setState({
      leftSidebarCollapsed: false,
      rightSidebarCollapsed: false,
      isFocusMode: false,
      rightTab: 'files',
      isMobileNavOpen: false,
      isMobileWorkspaceOpen: false,
      sessionSearchQuery: '',
      toasts: [],
      dialog: null,
    });
  });

  it('exposes Phase 1 defaults for focus mode, right tab, and mobile drawers', () => {
    const state = useUiStore.getState();
    expect(state.isFocusMode).toBe(false);
    expect(state.rightTab).toBe('files');
    expect(state.isMobileNavOpen).toBe(false);
    expect(state.isMobileWorkspaceOpen).toBe(false);
    expect(state.leftSidebarCollapsed).toBe(false);
    expect(state.rightSidebarCollapsed).toBe(false);
  });

  it('toggles focus mode and closes mobile overlays when entering focus mode', () => {
    useUiStore.setState({ isMobileNavOpen: true, isMobileWorkspaceOpen: true });

    useUiStore.getState().toggleFocusMode();
    expect(useUiStore.getState().isFocusMode).toBe(true);
    expect(useUiStore.getState().isMobileNavOpen).toBe(false);
    expect(useUiStore.getState().isMobileWorkspaceOpen).toBe(false);

    useUiStore.getState().setFocusMode(false);
    expect(useUiStore.getState().isFocusMode).toBe(false);
  });

  it('exits focus mode when explicitly toggling left or right sidebar', () => {
    useUiStore.setState({ isFocusMode: true, leftSidebarCollapsed: true });
    useUiStore.getState().toggleLeftSidebar();
    expect(useUiStore.getState().isFocusMode).toBe(false);
    expect(useUiStore.getState().leftSidebarCollapsed).toBe(false);

    useUiStore.setState({ isFocusMode: true, rightSidebarCollapsed: true });
    useUiStore.getState().toggleRightSidebar();
    expect(useUiStore.getState().isFocusMode).toBe(false);
    expect(useUiStore.getState().rightSidebarCollapsed).toBe(false);
  });

  it('switches right workspace tabs and mobile drawer states', () => {
    useUiStore.getState().setRightTab('plan');
    expect(useUiStore.getState().rightTab).toBe('plan');
    useUiStore.getState().setRightTab('files');
    expect(useUiStore.getState().rightTab).toBe('files');

    useUiStore.getState().setMobileNavOpen(true);
    useUiStore.getState().setMobileWorkspaceOpen(true);
    expect(useUiStore.getState().isMobileNavOpen).toBe(true);
    expect(useUiStore.getState().isMobileWorkspaceOpen).toBe(true);
  });
});
