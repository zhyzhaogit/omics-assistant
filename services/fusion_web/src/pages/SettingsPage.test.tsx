import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { SettingsPage } from './SettingsPage';
import { fusionClient } from '../api/fusionClient';
import { useOmicsStore } from '../store/useOmicsStore';
import { useUiStore } from '../store/uiStore';

vi.mock('../components/auth/AuthProvider', () => ({
  useAuth: () => ({
    user: { id: 'u1', username: 'alice', display_name: 'Alice', email: 'alice@example.org' },
    authMode: 'local',
    logout: vi.fn().mockResolvedValue(undefined),
  }),
}));

describe('SettingsPage', () => {
  beforeEach(() => {
    document.documentElement.className = '';
    useUiStore.setState({
      themeMode: 'paper',
      colorScheme: 'light',
      layoutConfig: { todo: true, results: true, notes: true, compute: true },
      dialog: null,
      toasts: [],
    });
    useOmicsStore.setState({
      locale: 'zh',
      activeProjectId: 'proj-1',
      projects: [{ id: 'proj-1', title: 'Alpha', description: 'RNA cohort' }],
      sessions: [{ id: 's1', title: 'Task 1', project_id: 'proj-1' }],
      capabilities: {
        runtime: { model: 'test-model', streaming: { mode: 'token_delta' } },
        executor: {
          languages: [{ id: 'python', available: true }],
          profiles: [{ id: 'r-base', language: 'r', available: true, packages: ['DESeq2'] }],
        },
        mcp_servers: [
          { name: 'ncbi', status: 'configured', transport: 'stdio', tool_count: 3 },
          { name: 'open', status: 'configured' },
          { name: 'closed', status: 'configured', tools: [], tool_count: 0 },
        ],
      },
    });
  });

  it('switches themes, color scheme, and locale from Personalization tab', async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={['/app/settings?tab=personalization']}>
        <SettingsPage />
      </MemoryRouter>,
    );

    await user.click(screen.getByRole('button', { name: /临床石板|Clinical Slate/i }));
    expect(useUiStore.getState().themeMode).toBe('slate');
    expect(document.documentElement.classList.contains('theme-slate')).toBe(true);

    await user.click(screen.getByRole('button', { name: /深色|Dark/i }));
    expect(useUiStore.getState().colorScheme).toBe('dark');
    expect(document.documentElement.classList.contains('dark')).toBe(true);

    await user.selectOptions(document.getElementById('settings-language-select')!, 'en');
    expect(useOmicsStore.getState().locale).toBe('en');
  });

  it('distinguishes missing MCP data from a reported empty configuration', () => {
    useOmicsStore.setState({ capabilities: null });
    render(
      <MemoryRouter initialEntries={['/app/settings?tab=connectors']}>
        <SettingsPage />
      </MemoryRouter>,
    );
    expect(screen.getByText('未获取到 MCP 服务配置')).toBeInTheDocument();
    act(() => useOmicsStore.setState({ capabilities: { mcp_servers: [] } }));
    expect(screen.getByText('未配置 MCP 服务')).toBeInTheDocument();
  });

  it('shows real compute profiles and read-only MCP connectors', () => {
    const { unmount } = render(
      <MemoryRouter initialEntries={['/app/settings?tab=compute']}>
        <SettingsPage />
      </MemoryRouter>,
    );
    expect(screen.getByText('r-base')).toBeInTheDocument();
    expect(screen.getByText('DESeq2')).toBeInTheDocument();
    expect(screen.getByText('test-model')).toBeInTheDocument();
    unmount();

    render(
      <MemoryRouter initialEntries={['/app/settings?tab=connectors']}>
        <SettingsPage />
      </MemoryRouter>,
    );
    expect(screen.getByText('ncbi')).toBeInTheDocument();
    expect(screen.getByText('允许 3 个工具')).toBeInTheDocument();
    expect(screen.getByText('允许 0 个工具')).toBeInTheDocument();
    expect(screen.getByText('未限制工具，数量未知')).toBeInTheDocument();
  });

  it('uses the newly selected locale for the save toast and gates MemoriesPanel until project loads', async () => {
    const updatePrefsSpy = vi.spyOn(fusionClient, 'updatePreferences').mockResolvedValueOnce({
      preferred_language: 'auto',
      plot_format: 'png',
      theme_mode: 'paper',
      color_scheme: 'light',
      ui_locale: 'en',
      updated_at: '2026-12-22T00:00:00Z',
    });
    const listMemoriesSpy = vi.spyOn(fusionClient, 'listProjectMemories').mockResolvedValue([]);

    const user = userEvent.setup();
    const { unmount } = render(
      <MemoryRouter initialEntries={['/app/settings?tab=personalization']}>
        <SettingsPage />
      </MemoryRouter>,
    );

    await user.selectOptions(document.getElementById('settings-language-select')!, 'en');
    await vi.waitFor(() => {
      expect(useUiStore.getState().toasts.some((toast) => toast.message === 'Preferences saved')).toBe(true);
    });
    expect(useUiStore.getState().toasts.some((toast) => toast.message === '偏好设置已保存')).toBe(false);
    unmount();

    useOmicsStore.setState({ activeProjectId: 'biomni-general-biology', projects: [] });
    render(
      <MemoryRouter initialEntries={['/app/settings?tab=memories']}>
        <SettingsPage />
      </MemoryRouter>,
    );
    expect(listMemoriesSpy).not.toHaveBeenCalled();

    updatePrefsSpy.mockRestore();
    listMemoriesSpy.mockRestore();
  });
});
