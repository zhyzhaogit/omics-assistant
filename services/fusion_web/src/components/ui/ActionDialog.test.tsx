import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { useUiStore } from '../../store/uiStore';
import { ActionDialog } from './ActionDialog';

describe('ActionDialog', () => {
  beforeEach(() => {
    useUiStore.setState({ dialog: null });
  });

  it('renders nothing when no dialog is active', () => {
    render(<ActionDialog />);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('handles confirm dialog and invokes onConfirm', () => {
    const onConfirm = vi.fn();
    useUiStore.getState().openDialog({
      kind: 'confirm',
      title: '删除任务',
      message: '确认删除？',
      destructive: true,
      onConfirm,
    });
    render(<ActionDialog />);
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('action-dialog-confirm'));
    expect(onConfirm).toHaveBeenCalledOnce();
    expect(useUiStore.getState().dialog).toBeNull();
  });

  it('handles prompt dialog input and passes edited value to onConfirm', () => {
    const onConfirm = vi.fn();
    useUiStore.getState().openDialog({
      kind: 'prompt',
      title: '重命名项目',
      defaultValue: 'Old Title',
      onConfirm,
    });
    render(<ActionDialog />);
    const input = screen.getByTestId('action-dialog-input');
    expect(input).toHaveValue('Old Title');
    fireEvent.change(input, { target: { value: 'New Title' } });
    fireEvent.click(screen.getByTestId('action-dialog-confirm'));
    expect(onConfirm).toHaveBeenCalledWith('New Title');
    expect(useUiStore.getState().dialog).toBeNull();
  });
});
