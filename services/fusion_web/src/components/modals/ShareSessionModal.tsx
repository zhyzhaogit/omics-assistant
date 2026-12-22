import { useCallback, useEffect, useState } from 'react';
import {
  Archive,
  Check,
  Copy,
  ExternalLink,
  Link2,
  Loader2,
  Plus,
  Trash2,
  X,
} from 'lucide-react';
import { fusionClient, type ApiReplaySummary } from '../../api/fusionClient';
import { useOmicsStore } from '../../store/useOmicsStore';
import { useUiStore } from '../../store/uiStore';
import { useI18n } from '../../i18n';
import { useEscapeKey } from '../../lib/useEscapeKey';
import { formatShortDate, formatZhDate } from '../../lib/utils';

function toAbsoluteUrl(rawUrl: string): string {
  if (!rawUrl) return '';
  if (/^https?:\/\//i.test(rawUrl)) return rawUrl;
  if (typeof window === 'undefined') return rawUrl;
  return `${window.location.origin}${rawUrl.startsWith('/') ? rawUrl : `/${rawUrl}`}`;
}

export function ShareSessionModal() {
  const { t, locale } = useI18n();
  const shareSessionId = useUiStore((state) => state.shareSessionId);
  const setShareSessionId = useUiStore((state) => state.setShareSessionId);
  const openDialog = useUiStore((state) => state.openDialog);
  const pushToast = useUiStore((state) => state.pushToast);

  const sessions = useOmicsStore((state) => state.sessions);
  const activeSessionId = useOmicsStore((state) => state.activeSessionId);
  const isExportingDossier = useOmicsStore((state) => state.isExportingDossier);
  const exportDossier = useOmicsStore((state) => state.exportDossier);

  const [replays, setReplays] = useState<ApiReplaySummary[]>([]);
  const [loading, setLoading] = useState(false);
  const [creating, setCreating] = useState(false);
  const [exportingLocal, setExportingLocal] = useState(false);
  const [revokingId, setRevokingId] = useState<string | null>(null);
  const [latestUrl, setLatestUrl] = useState('');
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  useEscapeKey(Boolean(shareSessionId), () => setShareSessionId(null));

  const session = shareSessionId
    ? sessions.find((item) => item.id === shareSessionId) ?? null
    : null;

  const fetchReplays = useCallback(async (sessionId: string) => {
    setLoading(true);
    setLoadError(null);
    try {
      const items = await fusionClient.listReplays(sessionId);
      setReplays(items);
      if (items[0]?.view_url) {
        setLatestUrl(toAbsoluteUrl(items[0].view_url));
      } else {
        setLatestUrl('');
      }
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      setLoadError(message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!shareSessionId) {
      setReplays([]);
      setLatestUrl('');
      setLoadError(null);
      setCopiedId(null);
      return;
    }
    void fetchReplays(shareSessionId);
  }, [shareSessionId, fetchReplays]);

  if (!shareSessionId) return null;

  const copyText = async (text: string, marker: string) => {
    try {
      await navigator.clipboard?.writeText(text);
      setCopiedId(marker);
      pushToast(t('shareModalCopiedToast'), 'success');
      window.setTimeout(() => setCopiedId((curr) => (curr === marker ? null : curr)), 2000);
    } catch {
      pushToast(t('toastCopyFailed'), 'error');
    }
  };

  const handleCreateReplay = async () => {
    if (!shareSessionId || creating) return;
    setCreating(true);
    try {
      const createdUrl = await fusionClient.createReplay(shareSessionId);
      const absolute = toAbsoluteUrl(createdUrl);
      setLatestUrl(absolute);
      pushToast(t('shareModalCreatedToast'), 'success');
      await fetchReplays(shareSessionId);
      setLatestUrl(absolute);
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      pushToast(t('shareModalCreateFailed', { message }), 'error');
    } finally {
      setCreating(false);
    }
  };

  const handleRevokeReplay = (replay: ApiReplaySummary) => {
    openDialog({
      kind: 'confirm',
      title: t('shareModalRevokeBtn'),
      message: t('shareModalRevokeConfirm'),
      confirmLabel: t('shareModalRevokeBtn'),
      destructive: true,
      onConfirm: () => {
        void (async () => {
          setRevokingId(replay.id);
          try {
            await fusionClient.revokeReplay(replay.id);
            const next = replays.filter((item) => item.id !== replay.id);
            setReplays(next);
            const revokedAbs = toAbsoluteUrl(replay.view_url);
            if (latestUrl === revokedAbs) {
              setLatestUrl(next[0]?.view_url ? toAbsoluteUrl(next[0].view_url) : '');
            }
            pushToast(t('shareModalRevokedToast'), 'info');
          } catch (error) {
            const message = error instanceof Error ? error.message : String(error);
            pushToast(t('shareModalRevokeFailed', { message }), 'error');
          } finally {
            setRevokingId(null);
          }
        })();
      },
    });
  };

  const handleExportDossier = async () => {
    if (exportingLocal || isExportingDossier) return;
    if (shareSessionId === activeSessionId) {
      const ok = await exportDossier();
      pushToast(ok ? t('toastDossierExported') : t('toastDossierExportFailed'), ok ? 'success' : 'error');
      return;
    }
    setExportingLocal(true);
    try {
      await fusionClient.downloadResearchDossier(shareSessionId);
      pushToast(t('toastDossierExported'), 'success');
    } catch {
      pushToast(t('toastDossierExportFailed'), 'error');
    } finally {
      setExportingLocal(false);
    }
  };

  const formatCreatedAt = (iso: string) => (locale === 'zh' ? formatZhDate(iso) : formatShortDate(iso));
  const dossierBusy = exportingLocal || isExportingDossier;

  return (
    <div
      className="fixed inset-0 z-[100] flex items-center justify-center bg-black/35 p-4 backdrop-blur-[1px]"
      onClick={() => setShareSessionId(null)}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="share-session-title"
        onClick={(event) => event.stopPropagation()}
        className="w-full max-w-[540px] space-y-5 rounded-2xl border border-border bg-popover p-6 text-popover-foreground shadow-2xl"
      >
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <h2 id="share-session-title" className="font-serif text-[22px] leading-tight text-foreground">
              {t('shareModalTitle')}
            </h2>
            <p className="mt-1 truncate text-[13px] font-medium text-foreground/85">
              {session?.title || shareSessionId}
            </p>
            <p className="mt-0.5 text-[12px] text-muted-foreground">{t('shareModalSubtitle')}</p>
          </div>
          <button
            type="button"
            aria-label={t('close')}
            onClick={() => setShareSessionId(null)}
            className="rounded-md p-1 text-muted-foreground transition hover:bg-sidebar-accent hover:text-foreground"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-2 text-[12.5px] font-medium text-foreground">
            <Link2 className="h-4 w-4 text-primary-text" />
            <span>{t('shareModalListHeading')}</span>
          </div>
          <button
            id="create-replay-button"
            type="button"
            disabled={creating}
            onClick={() => void handleCreateReplay()}
            className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-lg border border-border bg-primary px-3 text-[12.5px] font-medium text-primary-foreground transition hover:brightness-95 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {creating ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Plus className="h-3.5 w-3.5" />}
            <span>{creating ? t('shareModalCreating') : t('shareModalCreateBtn')}</span>
          </button>
        </div>

        {latestUrl ? (
          <div className="rounded-xl border border-border/40 bg-accent/35 p-3">
            <div className="mb-1 text-[11px] font-mono uppercase tracking-wider text-muted-foreground">
              {t('replayReadyTitle')}
            </div>
            <div className="flex items-center gap-2">
              <a
                id="replay-link"
                href={latestUrl}
                target="_blank"
                rel="noreferrer"
                className="min-w-0 flex-1 truncate rounded-md border border-border/25 bg-background px-2.5 py-1.5 font-mono text-[12px] text-link underline-offset-2 hover:underline"
              >
                {latestUrl}
              </a>
              <button
                type="button"
                onClick={() => void copyText(latestUrl, 'latest')}
                className="inline-flex h-8 shrink-0 items-center gap-1 rounded-lg border border-border/35 bg-background px-2.5 text-[12px] font-medium text-foreground transition hover:bg-sidebar-accent"
              >
                {copiedId === 'latest' ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                <span>{copiedId === 'latest' ? t('copied') : t('shareModalCopyBtn')}</span>
              </button>
            </div>
          </div>
        ) : null}

        <div className="max-h-[220px] space-y-2 overflow-y-auto pr-1">
          {loading ? (
            <div className="flex items-center justify-center gap-2 py-6 text-[13px] text-muted-foreground">
              <Loader2 className="h-4 w-4 animate-spin" />
              <span>{t('shareModalLoading')}</span>
            </div>
          ) : loadError ? (
            <div className="rounded-lg border border-destructive/35 bg-destructive/10 px-3 py-2.5 text-[12.5px] text-destructive">
              {t('shareModalLoadFailed', { message: loadError })}
            </div>
          ) : replays.length === 0 ? (
            <div className="rounded-xl border border-dashed border-border/30 py-6 text-center text-[13px] text-muted-foreground">
              {t('shareModalEmpty')}
            </div>
          ) : (
            replays.map((replay) => {
              const absUrl = toAbsoluteUrl(replay.view_url);
              const isCopied = copiedId === replay.id;
              return (
                <div
                  key={replay.id}
                  className="flex items-center justify-between gap-2 rounded-xl border border-border/20 bg-card px-3 py-2.5"
                >
                  <div className="min-w-0 flex-1">
                    <div className="truncate font-mono text-[12px] text-foreground">
                      {replay.view_url || `/replay/${replay.id}/view`}
                    </div>
                    <div className="mt-0.5 text-[11.5px] text-muted-foreground">
                      {t('shareModalCreatedAt', { date: formatCreatedAt(replay.created_at) })}
                    </div>
                  </div>
                  <div className="flex shrink-0 items-center gap-1">
                    <button
                      type="button"
                      title={t('shareModalCopyBtn')}
                      aria-label={t('shareModalCopyBtn')}
                      onClick={() => void copyText(absUrl, replay.id)}
                      className="rounded-md p-1.5 text-muted-foreground transition hover:bg-sidebar-accent hover:text-foreground"
                    >
                      {isCopied ? <Check className="h-3.5 w-3.5 text-emerald-600" /> : <Copy className="h-3.5 w-3.5" />}
                    </button>
                    <a
                      href={absUrl}
                      target="_blank"
                      rel="noreferrer"
                      title={t('shareModalOpenBtn')}
                      aria-label={t('shareModalOpenBtn')}
                      className="rounded-md p-1.5 text-muted-foreground transition hover:bg-sidebar-accent hover:text-foreground"
                    >
                      <ExternalLink className="h-3.5 w-3.5" />
                    </a>
                    <button
                      type="button"
                      disabled={revokingId === replay.id}
                      title={t('shareModalRevokeBtn')}
                      aria-label={t('shareModalRevokeBtn')}
                      onClick={() => handleRevokeReplay(replay)}
                      className="rounded-md p-1.5 text-muted-foreground transition hover:bg-destructive/10 hover:text-destructive disabled:opacity-50"
                    >
                      {revokingId === replay.id ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Trash2 className="h-3.5 w-3.5" />
                      )}
                    </button>
                  </div>
                </div>
              );
            })
          )}
        </div>

        <div className="flex items-center justify-between gap-3 border-t border-border/15 pt-4">
          <div className="min-w-0">
            <div className="flex items-center gap-1.5 text-[13px] font-medium text-foreground">
              <Archive className="h-4 w-4 text-muted-foreground" />
              <span>{t('shareModalExportDossierHeading')}</span>
            </div>
            <p className="mt-0.5 text-[12px] text-muted-foreground">
              {t('shareModalExportDossierDesc')}
            </p>
          </div>
          <button
            type="button"
            disabled={dossierBusy}
            onClick={() => void handleExportDossier()}
            className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-lg border border-border/35 bg-sidebar-accent px-3 text-[12.5px] font-medium text-foreground transition hover:bg-accent disabled:opacity-50"
          >
            {dossierBusy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Archive className="h-3.5 w-3.5" />}
            <span>{dossierBusy ? t('exportingDossier') : t('shareModalExportDossierBtn')}</span>
          </button>
        </div>
      </div>
    </div>
  );
}
