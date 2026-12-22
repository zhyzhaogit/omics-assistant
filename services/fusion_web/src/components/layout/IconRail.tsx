import { useEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import {
  BookOpen,
  FlaskConical,
  Folder,
  HelpCircle,
  Keyboard,
  LogOut,
  Settings,
  Wrench,
  Zap,
} from 'lucide-react';
import { BrandLogo } from '../common/BrandLogo';
import { useAuth } from '../auth/AuthProvider';
import { useOmicsStore } from '../../store/useOmicsStore';
import { useUiStore } from '../../store/uiStore';
import { useI18n } from '../../i18n';
import { cn } from '../../lib/utils';

export interface IconRailProps {
  onNavigate?: () => void;
}

function getUserInitials(name: string): string {
  const trimmed = name.trim();
  if (!trimmed) return '?';
  const parts = trimmed.split(/\s+/).filter(Boolean);
  if (parts.length >= 2) {
    return `${parts[0].charAt(0)}${parts[1].charAt(0)}`.toUpperCase();
  }
  if (/[\u4e00-\u9fff]/.test(trimmed)) {
    return trimmed.slice(-2);
  }
  return trimmed.slice(0, 2).toUpperCase();
}

export function IconRail({ onNavigate }: IconRailProps) {
  const location = useLocation();
  const navigate = useNavigate();
  const { t } = useI18n();
  const { user, authMode, logout } = useAuth();
  const activeProjectId = useOmicsStore((state) => state.activeProjectId);
  const setAllCapabilitiesOpen = useUiStore((state) => state.setAllCapabilitiesOpen);
  const openDialog = useUiStore((state) => state.openDialog);

  const [helpOpen, setHelpOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const helpRef = useRef<HTMLDivElement>(null);
  const profileRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const onDocClick = (event: MouseEvent) => {
      if (helpRef.current && !helpRef.current.contains(event.target as Node)) {
        setHelpOpen(false);
      }
      if (profileRef.current && !profileRef.current.contains(event.target as Node)) {
        setProfileOpen(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setHelpOpen(false);
        setProfileOpen(false);
      }
    };
    document.addEventListener('mousedown', onDocClick);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onDocClick);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, []);

  const projectsPath = activeProjectId ? `/app/projects/${activeProjectId}` : '/app';
  const isProjects =
    location.pathname.startsWith('/app/projects') ||
    location.pathname === '/app' ||
    location.pathname === '/app/';
  const isSkills = location.pathname.startsWith('/app/skills');
  const isProtocols = location.pathname.startsWith('/app/protocols');

  const displayName = user?.display_name || user?.username || t('roleResearcher');
  const subtitle = user?.email || user?.username || '';
  const initials = getUserInitials(displayName);

  const go = (to: string) => {
    navigate(to);
    onNavigate?.();
  };

  const handleLogout = () => {
    setProfileOpen(false);
    openDialog({
      kind: 'confirm',
      title: t('logout'),
      message: t('logoutConfirm'),
      destructive: true,
      onConfirm: () => {
        void logout();
      },
    });
  };

  return (
    <aside
      aria-label={t('railAria')}
      className="z-30 flex h-full w-[60px] shrink-0 select-none flex-col items-center justify-between bg-rail py-3 oa-border-r"
    >
      <div className="flex w-full flex-col items-center gap-3">
        <Link
          to={projectsPath}
          aria-label={t('brandHomeAria')}
          title={t('brandName')}
          onClick={() => onNavigate?.()}
          className="mb-1 flex items-center justify-center rounded-lg p-1 transition-opacity hover:opacity-85"
        >
          <BrandLogo size={34} />
        </Link>

        <nav className="flex w-full flex-col items-center gap-1">
          <button
            type="button"
            aria-label={t('projects')}
            title={t('railHomeTooltip')}
            onClick={() => go(projectsPath)}
            className="group flex w-full flex-col items-center gap-1 py-2"
          >
            <span
              className={cn(
                'flex h-9 w-9 items-center justify-center rounded-full border transition-colors',
                isProjects
                  ? 'border-border bg-primary text-primary-foreground'
                  : 'border-transparent text-foreground/75 group-hover:bg-sidebar-accent group-hover:text-foreground',
              )}
            >
              <Folder className="h-[18px] w-[18px]" strokeWidth={1.7} />
            </span>
            <span
              className={cn(
                'text-[11px] leading-none',
                isProjects ? 'font-medium text-foreground' : 'text-muted-foreground',
              )}
            >
              {t('projects')}
            </span>
          </button>

          <button
            type="button"
            data-testid="rail-protocols-button"
            aria-label={t('railProtocolsTooltip')}
            title={t('railProtocolsTooltip')}
            onClick={() => go('/app/protocols')}
            className="group flex w-full flex-col items-center gap-1 py-2"
          >
            <span
              className={cn(
                'flex h-9 w-9 items-center justify-center rounded-full border transition-colors',
                isProtocols
                  ? 'border-border bg-primary text-primary-foreground'
                  : 'border-transparent text-foreground/75 group-hover:bg-sidebar-accent group-hover:text-foreground',
              )}
            >
              <FlaskConical className="h-[18px] w-[18px]" strokeWidth={1.7} />
            </span>
            <span
              className={cn(
                'text-[11px] leading-none',
                isProtocols ? 'font-medium text-foreground' : 'text-muted-foreground',
              )}
            >
              {t('railProtocolsLabel')}
            </span>
          </button>

          <button
            type="button"
            aria-label={t('skillsTitle')}
            title={t('railSkillsTooltip')}
            onClick={() => go('/app/skills')}
            className="group flex w-full flex-col items-center gap-1 py-2"
          >
            <span
              className={cn(
                'flex h-9 w-9 items-center justify-center rounded-full border transition-colors',
                isSkills
                  ? 'border-border bg-primary text-primary-foreground'
                  : 'border-transparent text-foreground/75 group-hover:bg-sidebar-accent group-hover:text-foreground',
              )}
            >
              <Zap className="h-[18px] w-[18px]" strokeWidth={1.7} />
            </span>
            <span
              className={cn(
                'text-[11px] leading-none',
                isSkills ? 'font-medium text-foreground' : 'text-muted-foreground',
              )}
            >
              {t('railSkillsLabel')}
            </span>
          </button>
        </nav>
      </div>

      <div className="flex w-full flex-col items-center gap-2">
        <div ref={helpRef} className="relative flex w-full justify-center">
          <button
            type="button"
            aria-label={t('railHelpLabel')}
            aria-expanded={helpOpen}
            title={t('railHelpLabel')}
            onClick={() => {
              setHelpOpen((prev) => !prev);
              setProfileOpen(false);
            }}
            className="flex w-full flex-col items-center gap-1 py-1.5 text-foreground/75 transition-colors hover:text-foreground"
          >
            <HelpCircle className="h-[19px] w-[19px]" strokeWidth={1.6} />
            <span className="text-[11px] leading-none">{t('railHelpLabel')}</span>
          </button>

          {helpOpen ? (
            <div
              role="menu"
              aria-label={t('railHelpLabel')}
              className="oa-box absolute bottom-0 left-[56px] z-50 w-60 rounded-xl bg-popover p-2 text-[12.5px] text-popover-foreground shadow-xl"
            >
              <div className="border-b border-border/15 px-2 pb-2 pt-1">
                <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                  <Keyboard className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{t('railHelpShortcuts')}</span>
                </div>
                <div className="mt-1.5 space-y-1.5">
                  <div className="flex items-center justify-between gap-2 text-[12px]">
                    <span className="text-foreground/85">{t('railShortcutSearch')}</span>
                    <kbd className="rounded border border-border/25 bg-muted px-1.5 py-0.5 font-mono text-[10.5px] text-muted-foreground">
                      Ctrl+K
                    </kbd>
                  </div>
                  <div className="flex items-center justify-between gap-2 text-[12px]">
                    <span className="text-foreground/85">{t('railShortcutFocus')}</span>
                    <kbd className="rounded border border-border/25 bg-muted px-1.5 py-0.5 font-mono text-[10.5px] text-muted-foreground">
                      Ctrl+.
                    </kbd>
                  </div>
                  <div className="flex items-center justify-between gap-2 text-[12px]">
                    <span className="text-foreground/85">{t('railShortcutStop')}</span>
                    <kbd className="rounded border border-border/25 bg-muted px-1.5 py-0.5 font-mono text-[10.5px] text-muted-foreground">
                      Esc
                    </kbd>
                  </div>
                </div>
              </div>

              <div className="pt-1.5">
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setHelpOpen(false);
                    setAllCapabilitiesOpen(true);
                    onNavigate?.();
                  }}
                  className="flex w-full items-center gap-2.5 rounded-lg px-2 py-2 text-left text-foreground transition-colors hover:bg-sidebar-accent"
                >
                  <Wrench className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
                  <span>{t('railCapabilitiesBtn')}</span>
                </button>
                <div className="flex items-start gap-2.5 rounded-lg px-2 py-2 text-left text-muted-foreground">
                  <BookOpen className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                  <div className="min-w-0">
                    <div className="text-[12.5px] font-medium text-foreground">
                      {t('railHelpDocs')}
                    </div>
                    <div className="text-[11px] text-muted-foreground">
                      {t('railHelpDocsNote')}
                    </div>
                  </div>
                </div>
              </div>
            </div>
          ) : null}
        </div>

        <div ref={profileRef} className="relative flex w-full justify-center">
          <button
            type="button"
            aria-label={t('userProfile')}
            aria-expanded={profileOpen}
            title={displayName}
            onClick={() => {
              setProfileOpen((prev) => !prev);
              setHelpOpen(false);
            }}
            className="flex h-9 w-9 items-center justify-center rounded-full border border-border/25 bg-sidebar-accent text-[11px] font-medium text-foreground transition-colors hover:border-border"
          >
            {initials}
          </button>

          {profileOpen ? (
            <div
              role="menu"
              aria-label={t('account')}
              className="oa-box absolute bottom-0 left-[56px] z-50 w-56 rounded-xl bg-popover py-2 text-[13px] text-popover-foreground shadow-xl"
            >
              <div className="flex items-center gap-2.5 border-b border-border/15 px-3.5 pb-2.5">
                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-border/25 bg-sidebar-accent text-[11px] font-medium text-foreground">
                  {initials}
                </span>
                <div className="min-w-0">
                  <div className="truncate font-medium text-foreground">{displayName}</div>
                  {subtitle ? (
                    <div className="truncate text-[11.5px] text-muted-foreground">{subtitle}</div>
                  ) : null}
                </div>
              </div>

              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  setProfileOpen(false);
                  go('/app/settings');
                }}
                className="mt-1 flex w-full items-center gap-2.5 px-3.5 py-2 text-left text-foreground transition-colors hover:bg-sidebar-accent"
              >
                <Settings className="h-4 w-4 text-muted-foreground" aria-hidden="true" />
                <span>{t('settings')}</span>
              </button>

              {authMode !== 'disabled' ? (
                <button
                  type="button"
                  role="menuitem"
                  onClick={handleLogout}
                  className="flex w-full items-center gap-2.5 px-3.5 py-2 text-left text-destructive transition-colors hover:bg-destructive/10"
                >
                  <LogOut className="h-4 w-4" aria-hidden="true" />
                  <span>{t('logout')}</span>
                </button>
              ) : null}
            </div>
          ) : null}
        </div>
      </div>
    </aside>
  );
}
