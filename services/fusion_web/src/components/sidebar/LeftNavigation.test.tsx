import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { useOmicsStore } from '../../store/useOmicsStore';
import { LeftNavigation } from './LeftNavigation';

vi.mock('../auth/AuthProvider', () => ({
  useAuth: () => ({
    user: { id: 'user-1', username: 'researcher', display_name: 'Researcher' },
    authMode: 'disabled',
    logout: vi.fn(),
  }),
}));

describe('LeftNavigation product branding', () => {
  beforeEach(() => {
    useOmicsStore.setState({ locale: 'zh' });
  });

  it('presents the Omics Assistant brand without the retired product name', () => {
    render(<LeftNavigation />);

    expect(screen.getByRole('heading', { name: '组学助手' })).toBeInTheDocument();
    expect(screen.getByLabelText('组学助手 logo')).toBeInTheDocument();
    expect(screen.queryByText(/Biomni/i)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '切换界面语言' }));
    expect(screen.getByRole('heading', { name: 'Omics Assistant' })).toBeInTheDocument();
    expect(screen.getByLabelText('Omics Assistant logo')).toBeInTheDocument();
  });
});
