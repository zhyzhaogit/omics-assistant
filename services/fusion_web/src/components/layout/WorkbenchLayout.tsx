import { type ReactNode } from 'react';
import { Menu, Search, X } from 'lucide-react';
import { IconRail } from './IconRail';
import { ProjectSidebar } from './ProjectSidebar';
import { BrandLogo } from '../common/BrandLogo';
import { useUiStore } from '../../store/uiStore';
import { useI18n } from '../../i18n';
import { useEscapeKey } from '../../lib/useEscapeKey';

export interface WorkbenchLayoutProps {
  children: ReactNode;
  hideProjectSidebar?: boolean;
}

export function WorkbenchLayout({
  children,
  hideProjectSidebar = false,
}: WorkbenchLayoutProps) {
  const { t } = useI18n();
  const isMobileNavOpen = useUiStore((state) => state.isMobileNavOpen);
  const setMobileNavOpen = useUiStore((state) => state.setMobileNavOpen);
  const setSearchOpen = useUiStore((state) => state.setSearchOpen);

  useEscapeKey(isMobileNavOpen, () => setMobileNavOpen(false));

  return (
    <div className="flex h-screen w-full flex-col overflow-hidden bg-background text-[14px] text-foreground xl:flex-row">
      {/* Tablet / Mobile top header bar (<1280px) */}
      <header className="flex h-12 shrink-0 items-center justify-between gap-2 bg-rail px-3 biomni-border-b xl:hidden">
        <div className="flex min-w-0 items-center gap-2.5">
          <button
            type="button"
            data-testid="mobile-nav-open-btn"
            aria-label={t('mobileOpenNavAria')}
            aria-expanded={isMobileNavOpen}
            onClick={() => setMobileNavOpen(true)}
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md text-foreground/80 transition-colors hover:bg-sidebar-accent hover:text-foreground"
          >
            <Menu className="h-4 w-4" aria-hidden="true" />
          </button>
          <div className="flex min-w-0 items-center gap-2">
            <BrandLogo size={24} />
            <span className="truncate font-serif text-[16px] font-medium text-foreground">
              {t('brandName')}
            </span>
          </div>
        </div>

        <button
          type="button"
          aria-label={t('commonSearch')}
          onClick={() => setSearchOpen(true)}
          className="flex h-8 items-center gap-1.5 rounded-md border border-border/25 bg-card px-2.5 text-[12px] text-muted-foreground transition-colors hover:bg-sidebar-accent hover:text-foreground"
        >
          <Search className="h-3.5 w-3.5" aria-hidden="true" />
          <span className="hidden sm:inline">{t('commonSearch')}</span>
        </button>
      </header>

      {/* Desktop persistent IconRail + collapsible ProjectSidebar (>=1280px) */}
      <div className="hidden h-full shrink-0 xl:flex">
        <IconRail />
        {!hideProjectSidebar ? <ProjectSidebar /> : null}
      </div>

      {/* Tablet / Mobile slide-over navigation drawer (<1280px) */}
      {isMobileNavOpen ? (
        <div
          className="fixed inset-0 z-50 flex xl:hidden"
          role="dialog"
          aria-modal="true"
          aria-label={t('railAria')}
          data-testid="mobile-nav-drawer"
        >
          <div
            className="fixed inset-0 bg-foreground/35 backdrop-blur-xs"
            onClick={() => setMobileNavOpen(false)}
          />
          <div className="relative z-10 flex h-full max-w-[90vw] bg-sidebar shadow-2xl">
            <IconRail onNavigate={() => setMobileNavOpen(false)} />
            {!hideProjectSidebar ? (
              <ProjectSidebar inDrawer onNavigate={() => setMobileNavOpen(false)} />
            ) : null}
            <button
              type="button"
              aria-label={t('mobileCloseNavAria')}
              onClick={() => setMobileNavOpen(false)}
              className="absolute -right-10 top-3 flex h-8 w-8 items-center justify-center rounded-full border border-border bg-card text-foreground shadow-md"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        </div>
      ) : null}

      <main className="flex min-w-0 flex-1 flex-col overflow-hidden bg-background">
        {children}
      </main>
    </div>
  );
}
