import { fireEvent, render, screen } from '@testing-library/react';
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';
import { AppShell, getViewportMode } from './AppShell';

class MockResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}

beforeAll(() => {
  vi.stubGlobal('ResizeObserver', MockResizeObserver);
});

afterAll(() => {
  vi.unstubAllGlobals();
});

describe('getViewportMode breakpoints', () => {
  it('classifies desktop (>=1280), tablet (768-1279), and mobile (<768)', () => {
    expect(getViewportMode(1440)).toBe('desktop');
    expect(getViewportMode(1280)).toBe('desktop');
    expect(getViewportMode(1279)).toBe('tablet');
    expect(getViewportMode(1024)).toBe('tablet');
    expect(getViewportMode(768)).toBe('tablet');
    expect(getViewportMode(767)).toBe('mobile');
    expect(getViewportMode(390)).toBe('mobile');
  });
});

describe('AppShell layout modes', () => {
  const left = <div>LEFT_NAV_CONTENT</div>;
  const center = <div>CENTER_CHAT_CONTENT</div>;
  const right = <div>RIGHT_WORKSPACE_CONTENT</div>;

  it('renders 3 columns on desktop normal mode with no 4th preview-pane', () => {
    render(<AppShell left={left} center={center} right={right} viewportMode="desktop" />);

    expect(screen.getByTestId('app-shell')).toHaveAttribute('data-layout-mode', 'three-col');
    expect(screen.getByText('LEFT_NAV_CONTENT')).toBeInTheDocument();
    expect(screen.getByText('CENTER_CHAT_CONTENT')).toBeInTheDocument();
    expect(screen.getByText('RIGHT_WORKSPACE_CONTENT')).toBeInTheDocument();
    expect(document.getElementById('preview-pane')).toBeNull();
  });

  it('renders Golden 2-col split on desktop when previewActive and leftCollapsed', () => {
    render(
      <AppShell
        left={left}
        center={center}
        right={right}
        leftCollapsed
        previewActive
        viewportMode="desktop"
      />,
    );

    expect(screen.getByTestId('app-shell')).toHaveAttribute('data-layout-mode', 'golden-split');
    expect(screen.queryByText('LEFT_NAV_CONTENT')).not.toBeInTheDocument();
    expect(screen.getByText('CENTER_CHAT_CONTENT')).toBeInTheDocument();
    expect(screen.getByText('RIGHT_WORKSPACE_CONTENT')).toBeInTheDocument();
    expect(document.getElementById('preview-pane')).toBeNull();
  });

  it('hides both sidebars and centers conversation column in Focus Mode', () => {
    render(
      <AppShell
        left={left}
        center={center}
        right={right}
        focusMode
        viewportMode="desktop"
      />,
    );

    expect(screen.getByTestId('app-shell')).toHaveAttribute('data-layout-mode', 'focus');
    expect(screen.queryByText('LEFT_NAV_CONTENT')).not.toBeInTheDocument();
    expect(screen.queryByText('RIGHT_WORKSPACE_CONTENT')).not.toBeInTheDocument();
    const centerPane = screen.getByTestId('center-pane');
    expect(centerPane).toHaveClass('max-w-3xl');
    expect(screen.getByText('CENTER_CHAT_CONTENT')).toBeInTheDocument();
  });

  it('renders tablet 2-col layout with slide-over Left Nav drawer', () => {
    const onCloseMobileNav = vi.fn();
    render(
      <AppShell
        left={left}
        center={center}
        right={right}
        viewportMode="tablet"
        mobileNavOpen
        onCloseMobileNav={onCloseMobileNav}
      />,
    );

    expect(screen.getByTestId('app-shell')).toHaveAttribute('data-viewport-mode', 'tablet');
    expect(screen.getByTestId('mobile-nav-drawer')).toBeInTheDocument();
    expect(screen.getByText('LEFT_NAV_CONTENT')).toBeInTheDocument();
    expect(screen.getByText('CENTER_CHAT_CONTENT')).toBeInTheDocument();
    expect(screen.getByText('RIGHT_WORKSPACE_CONTENT')).toBeInTheDocument();

    fireEvent.click(screen.getByTestId('mobile-nav-backdrop'));
    expect(onCloseMobileNav).toHaveBeenCalledOnce();
  });

  it('renders mobile single-column layout with nav drawer and workspace bottom sheet', () => {
    const onCloseMobileWorkspace = vi.fn();
    render(
      <AppShell
        left={left}
        center={center}
        right={right}
        viewportMode="mobile"
        mobileWorkspaceOpen
        onCloseMobileWorkspace={onCloseMobileWorkspace}
      />,
    );

    expect(screen.getByTestId('app-shell')).toHaveAttribute('data-layout-mode', 'mobile');
    expect(screen.getByText('CENTER_CHAT_CONTENT')).toBeInTheDocument();
    expect(screen.queryByTestId('mobile-nav-drawer')).not.toBeInTheDocument();
    expect(screen.getByTestId('mobile-workspace-sheet')).toBeInTheDocument();
    expect(screen.getByText('RIGHT_WORKSPACE_CONTENT')).toBeInTheDocument();

    fireEvent.keyDown(window, { key: 'Escape' });
    expect(onCloseMobileWorkspace).toHaveBeenCalledOnce();
  });
});
