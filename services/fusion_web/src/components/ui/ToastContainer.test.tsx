import { act, fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import { useUiStore } from '../../store/uiStore';
import { ToastContainer } from './ToastContainer';

describe('ToastContainer and uiStore', () => {
  beforeEach(() => {
    useUiStore.setState({
      leftSidebarCollapsed: false,
      sessionSearchQuery: '',
      toasts: [],
    });
  });

  it('toggles sidebar collapsed state and filters session search query', () => {
    expect(useUiStore.getState().leftSidebarCollapsed).toBe(false);
    useUiStore.getState().toggleLeftSidebar();
    expect(useUiStore.getState().leftSidebarCollapsed).toBe(true);
    useUiStore.getState().setSessionSearchQuery('EGFR');
    expect(useUiStore.getState().sessionSearchQuery).toBe('EGFR');
  });

  it('renders pushed toasts and dismisses them when closed', () => {
    render(<ToastContainer />);
    expect(screen.queryByTestId('toast-container')).not.toBeInTheDocument();

    act(() => {
      useUiStore.getState().pushToast('Uploaded 2 files', 'success');
    });
    expect(screen.getByTestId('toast-container')).toBeInTheDocument();
    expect(screen.getByText('Uploaded 2 files')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Close notification' }));
    expect(screen.queryByText('Uploaded 2 files')).not.toBeInTheDocument();
  });
});
