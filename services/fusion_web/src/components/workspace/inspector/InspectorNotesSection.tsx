import { useEffect, useRef, useState } from 'react';
import { Brain, ChevronDown, ChevronRight, StickyNote, X } from 'lucide-react';
import { fusionClient } from '../../../api/fusionClient';
import { useOmicsStore } from '../../../store/useOmicsStore';
import { useUiStore } from '../../../store/uiStore';
import { useI18n } from '../../../i18n';
import { MemoriesPanel } from '../../governance/MemoriesPanel';

export function InspectorNotesSection() {
  const { t } = useI18n();
  const activeSessionId = useOmicsStore((state) => state.activeSessionId);
  const activeProjectId = useOmicsStore((state) => state.activeProjectId);
  const showNotes = useUiStore((state) => state.layoutConfig.notes);
  const toggleLayoutPanel = useUiStore((state) => state.toggleLayoutPanel);
  const pushToast = useUiStore((state) => state.pushToast);

  const [notesExpanded, setNotesExpanded] = useState(false);
  const [memoriesExpanded, setMemoriesExpanded] = useState(false);
  const [noteContent, setNoteContent] = useState('');
  const [noteStatus, setNoteStatus] = useState<'idle' | 'saving' | 'saved'>('idle');
  const noteSaveTimerRef = useRef<number | null>(null);
  const noteLoadedSessionRef = useRef<string | null>(null);
  const pendingNoteRef = useRef<{ sessionId: string; content: string } | null>(null);

  useEffect(() => {
    const flushPendingNoteKeepalive = () => {
      if (noteSaveTimerRef.current !== null && typeof window !== 'undefined') {
        window.clearTimeout(noteSaveTimerRef.current);
        noteSaveTimerRef.current = null;
      }
      const pending = pendingNoteRef.current;
      if (pending) {
        pendingNoteRef.current = null;
        fusionClient.saveSessionNoteKeepalive(pending.sessionId, pending.content);
      }
    };
    window.addEventListener('beforeunload', flushPendingNoteKeepalive);
    window.addEventListener('pagehide', flushPendingNoteKeepalive);
    return () => {
      window.removeEventListener('beforeunload', flushPendingNoteKeepalive);
      window.removeEventListener('pagehide', flushPendingNoteKeepalive);
    };
  }, []);

  useEffect(() => {
    const flushPendingNote = () => {
      if (noteSaveTimerRef.current !== null && typeof window !== 'undefined') {
        window.clearTimeout(noteSaveTimerRef.current);
        noteSaveTimerRef.current = null;
      }
      const pending = pendingNoteRef.current;
      if (pending) {
        pendingNoteRef.current = null;
        void fusionClient.saveSessionNote(pending.sessionId, pending.content).catch(() => {});
      }
    };

    setNoteContent('');
    setNotesExpanded(false);
    setNoteStatus('idle');
    noteLoadedSessionRef.current = null;
    if (!activeSessionId) {
      return flushPendingNote;
    }
    let cancelled = false;
    void fusionClient
      .getSessionNote(activeSessionId)
      .then((res) => {
        if (cancelled) return;
        noteLoadedSessionRef.current = activeSessionId;
        const content = res.content ?? '';
        setNoteContent(content);
        if (content.trim().length > 0) {
          setNotesExpanded(true);
        }
        setNoteStatus('idle');
      })
      .catch(() => {
        if (!cancelled) noteLoadedSessionRef.current = activeSessionId;
      });
    return () => {
      cancelled = true;
      flushPendingNote();
    };
  }, [activeSessionId]);

  const handleNoteChange = (value: string) => {
    setNoteContent(value);
    if (!activeSessionId || noteLoadedSessionRef.current !== activeSessionId) return;
    setNoteStatus('saving');
    if (noteSaveTimerRef.current !== null && typeof window !== 'undefined') {
      window.clearTimeout(noteSaveTimerRef.current);
    }
    const targetSession = activeSessionId;
    pendingNoteRef.current = { sessionId: targetSession, content: value };
    noteSaveTimerRef.current = window.setTimeout(() => {
      noteSaveTimerRef.current = null;
      pendingNoteRef.current = null;
      void fusionClient
        .saveSessionNote(targetSession, value)
        .then(() => {
          if (useOmicsStore.getState().activeSessionId === targetSession) {
            setNoteStatus('saved');
          }
        })
        .catch((err) => {
          if (useOmicsStore.getState().activeSessionId === targetSession) {
            setNoteStatus('idle');
            pushToast(
              t('inspectorNotesSaveFailed', {
                message: err instanceof Error ? err.message : String(err),
              }),
              'error',
            );
          }
        });
    }, 450);
  };

  return (
    <>
      {showNotes ? (
        <section
          data-testid="inspector-notes-section"
          className="flex shrink-0 flex-col border-b border-border/15"
        >
          <div className="oa-section-underline flex items-center justify-between gap-1 px-2.5 py-2">
            <button
              type="button"
              onClick={() => setNotesExpanded((v) => !v)}
              className="flex min-w-0 items-center gap-1 text-[12.5px] font-medium text-foreground cursor-pointer"
            >
              {notesExpanded ? (
                <ChevronDown className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
              ) : (
                <ChevronRight className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
              )}
              <StickyNote className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
              <span className="truncate">{t('inspectorNotesHeading')}</span>
            </button>
            <div className="flex items-center gap-1.5">
              {noteStatus === 'saving' ? (
                <span className="font-mono text-[10px] text-muted-foreground">
                  {t('inspectorNotesSaving')}
                </span>
              ) : noteStatus === 'saved' ? (
                <span className="font-mono text-[10px] text-emerald-600 dark:text-emerald-400">
                  {t('inspectorNotesSaved')}
                </span>
              ) : null}
              <button
                type="button"
                title={t('inspectorHidePanel')}
                onClick={() => toggleLayoutPanel('notes')}
                className="rounded p-0.5 text-muted-foreground hover:bg-sidebar-accent hover:text-foreground cursor-pointer"
              >
                <X className="h-3 w-3" />
              </button>
            </div>
          </div>
          {notesExpanded ? (
            <div className="p-2.5">
              <textarea
                aria-label={t('inspectorNotesHeading')}
                value={noteContent}
                onChange={(e) => handleNoteChange(e.target.value)}
                disabled={!activeSessionId}
                rows={4}
                placeholder={t('inspectorNotesPlaceholder')}
                className="w-full resize-y rounded-lg border border-border/20 bg-sidebar/40 px-2.5 py-1.5 text-[12px] leading-relaxed text-foreground placeholder:text-muted-foreground outline-none focus:border-border disabled:opacity-50"
              />
            </div>
          ) : null}
        </section>
      ) : null}

      {activeSessionId && activeProjectId ? (
        <section className="flex shrink-0 flex-col border-b border-border/15">
          <div className="oa-section-underline flex items-center justify-between gap-1 px-2.5 py-2">
            <button
              type="button"
              onClick={() => setMemoriesExpanded((v) => !v)}
              className="flex min-w-0 items-center gap-1 text-[12.5px] font-medium text-foreground cursor-pointer"
            >
              {memoriesExpanded ? (
                <ChevronDown className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
              ) : (
                <ChevronRight className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
              )}
              <Brain className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
              <span className="truncate">{t('memoriesTitle')}</span>
            </button>
          </div>
          {memoriesExpanded ? (
            <div className="max-h-[240px] overflow-y-auto p-2.5">
              <MemoriesPanel projectId={activeProjectId} sessionId={activeSessionId} compact />
            </div>
          ) : null}
        </section>
      ) : null}
    </>
  );
}
