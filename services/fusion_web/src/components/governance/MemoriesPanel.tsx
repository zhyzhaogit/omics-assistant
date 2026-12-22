import { type FormEvent, useCallback, useEffect, useRef, useState } from 'react';
import { CheckCircle2, Clock, Loader2, Plus, Sparkles } from 'lucide-react';
import { fusionClient, type ApiScientificMemory } from '../../api/fusionClient';
import { useI18n } from '../../i18n';
import { useUiStore } from '../../store/uiStore';
import { cn } from '../../lib/utils';

interface MemoriesPanelProps {
  projectId: string;
  sessionId?: string | null;
  compact?: boolean;
}

export function MemoriesPanel({ projectId, sessionId, compact = false }: MemoriesPanelProps) {
  const { t } = useI18n();
  const pushToast = useUiStore((state) => state.pushToast);

  const [memories, setMemories] = useState<ApiScientificMemory[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showCreate, setShowCreate] = useState(false);
  const [statement, setStatement] = useState('');
  const [memoryType, setMemoryType] = useState<'semantic' | 'procedural' | 'episodic'>('semantic');
  const [organism, setOrganism] = useState('');
  const [assay, setAssay] = useState('');
  const [saving, setSaving] = useState(false);
  const [approvingId, setApprovingId] = useState<string | null>(null);
  const [generalizableById, setGeneralizableById] = useState<Record<string, boolean>>({});
  const loadSeqRef = useRef(0);

  const loadMemories = useCallback(async () => {
    if (!projectId && !sessionId) return;
    const seq = ++loadSeqRef.current;
    setLoading(true);
    setError(null);
    try {
      const items = sessionId
        ? await fusionClient.listSessionMemories(sessionId)
        : await fusionClient.listProjectMemories(projectId, true);
      if (loadSeqRef.current !== seq) return;
      setMemories(items);
    } catch (err) {
      if (loadSeqRef.current !== seq) return;
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      if (loadSeqRef.current === seq) {
        setLoading(false);
      }
    }
  }, [projectId, sessionId]);

  useEffect(() => {
    void loadMemories();
  }, [loadMemories]);

  const handleCreate = async (event: FormEvent) => {
    event.preventDefault();
    if (!statement.trim() || !projectId || saving) return;
    setSaving(true);
    try {
      await fusionClient.createProjectMemory(projectId, {
        statement: statement.trim(),
        memory_type: memoryType,
        ...(organism.trim() ? { organism: organism.trim() } : {}),
        ...(assay.trim() ? { assay: assay.trim() } : {}),
      });
      setStatement('');
      setOrganism('');
      setAssay('');
      setShowCreate(false);
      pushToast(t('memoriesCreated'), 'success');
      await loadMemories();
    } catch (err) {
      pushToast(t('toastActionFailed', { message: err instanceof Error ? err.message : String(err) }), 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleApprove = async (memory: ApiScientificMemory) => {
    setApprovingId(memory.memory_id);
    try {
      const generalizable = generalizableById[memory.memory_id] ?? false;
      await fusionClient.approveMemory(memory.memory_id, generalizable);
      pushToast(t('memoriesApprovedToast'), 'success');
      await loadMemories();
    } catch (err) {
      pushToast(t('toastActionFailed', { message: err instanceof Error ? err.message : String(err) }), 'error');
    } finally {
      setApprovingId(null);
    }
  };

  return (
    <div className={cn('space-y-3', compact && 'text-[12px]')}>
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          {!compact ? (
            <>
              <h2 className="font-serif text-[20px] text-foreground">{t('memoriesTitle')}</h2>
              <p className="mt-0.5 text-[13px] text-muted-foreground">{t('memoriesSubtitle')}</p>
            </>
          ) : (
            <span className="text-[11px] text-muted-foreground">
              {sessionId ? t('memoriesScopeSession') : t('memoriesScopeProject')}
            </span>
          )}
        </div>
        <button
          type="button"
          onClick={() => setShowCreate((v) => !v)}
          className="inline-flex h-7 shrink-0 items-center gap-1 rounded-full border border-border/35 bg-card px-2.5 text-[11.5px] font-medium text-foreground transition hover:border-border"
        >
          <Plus className="h-3 w-3" />
          <span>{t('memoriesNewBtn')}</span>
        </button>
      </div>

      {showCreate ? (
        <form
          onSubmit={(e) => void handleCreate(e)}
          className="space-y-2.5 rounded-xl border border-border/25 bg-sidebar/50 p-3"
        >
          <textarea
            value={statement}
            onChange={(e) => setStatement(e.target.value)}
            rows={compact ? 2 : 3}
            placeholder={t('memoriesStatementPlaceholder')}
            className="w-full resize-y rounded-lg border border-border/30 bg-background px-2.5 py-1.5 text-[12.5px] text-foreground outline-none focus:border-border"
          />
          <div className="flex flex-wrap items-center gap-2">
            <select
              value={memoryType}
              onChange={(e) => setMemoryType(e.target.value as 'semantic' | 'procedural' | 'episodic')}
              className="h-8 rounded-lg border border-border/30 bg-background px-2 text-[12px] text-foreground outline-none"
            >
              <option value="semantic">{t('memoriesTypeSemantic')}</option>
              <option value="procedural">{t('memoriesTypeProcedural')}</option>
              <option value="episodic">{t('memoriesTypeEpisodic')}</option>
            </select>
            {!compact ? (
              <>
                <input
                  value={organism}
                  onChange={(e) => setOrganism(e.target.value)}
                  placeholder="Organism (e.g. human)"
                  className="h-8 w-36 rounded-lg border border-border/30 bg-background px-2.5 text-[12px] text-foreground outline-none"
                />
                <input
                  value={assay}
                  onChange={(e) => setAssay(e.target.value)}
                  placeholder="Assay (e.g. rna_seq)"
                  className="h-8 w-36 rounded-lg border border-border/30 bg-background px-2.5 text-[12px] text-foreground outline-none"
                />
              </>
            ) : null}
            <button
              type="submit"
              disabled={!statement.trim() || saving}
              className="ml-auto inline-flex h-8 items-center gap-1 rounded-full bg-primary px-3 text-[12px] font-medium text-primary-foreground transition hover:brightness-95 disabled:opacity-50"
            >
              {saving ? <Loader2 className="h-3 w-3 animate-spin" /> : <Sparkles className="h-3 w-3" />}
              <span>{t('save')}</span>
            </button>
          </div>
        </form>
      ) : null}

      {loading ? (
        <div className="flex items-center gap-2 py-4 text-[12px] text-muted-foreground">
          <Loader2 className="h-3.5 w-3.5 animate-spin" />
          <span>{t('commonLoading')}</span>
        </div>
      ) : error ? (
        <div className="rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-[12px] text-destructive">
          {error}
        </div>
      ) : memories.length === 0 ? (
        <div className="rounded-xl border border-dashed border-border/25 py-5 text-center text-[12px] text-muted-foreground">
          {t('memoriesEmpty')}
        </div>
      ) : (
        <ul className="space-y-2">
          {memories.map((mem) => {
            const approved = Boolean(mem.approved_by);
            return (
              <li
                key={mem.memory_id}
                className="rounded-xl border border-border/20 bg-card p-3 space-y-2"
              >
                <div className="flex items-start justify-between gap-2">
                  <p className="text-[12.5px] leading-relaxed text-foreground">{mem.statement}</p>
                  <span
                    className={cn(
                      'inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-[10.5px] font-medium',
                      approved
                        ? 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
                        : 'bg-amber-500/15 text-amber-800 dark:text-amber-300',
                    )}
                  >
                    {approved ? (
                      <CheckCircle2 className="h-3 w-3" />
                    ) : (
                      <Clock className="h-3 w-3" />
                    )}
                    <span>{approved ? t('memoriesApprovedBadge') : t('memoriesPendingBadge')}</span>
                  </span>
                </div>
                <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-muted-foreground">
                  <div className="flex flex-wrap items-center gap-1.5 font-mono">
                    <span className="rounded bg-sidebar px-1.5 py-0.5">{mem.memory_type}</span>
                    {mem.scope ? <span className="rounded bg-sidebar px-1.5 py-0.5">{mem.scope}</span> : null}
                    {mem.organism ? <span>{mem.organism}</span> : null}
                    {mem.assay ? <span>{mem.assay}</span> : null}
                    {mem.approved_by ? <span>· {mem.approved_by}</span> : null}
                  </div>
                  {!approved ? (
                    <div className="flex items-center gap-2">
                      <label className="inline-flex cursor-pointer items-center gap-1 text-[11px] text-foreground/80">
                        <input
                          type="checkbox"
                          checked={generalizableById[mem.memory_id] ?? false}
                          onChange={(e) =>
                            setGeneralizableById((prev) => ({
                              ...prev,
                              [mem.memory_id]: e.target.checked,
                            }))
                          }
                          className="h-3 w-3 rounded border-border"
                        />
                        <span>{t('memoriesGeneralizableLabel')}</span>
                      </label>
                      <button
                        type="button"
                        disabled={approvingId === mem.memory_id}
                        onClick={() => void handleApprove(mem)}
                        className="inline-flex h-6 items-center gap-1 rounded-full border border-emerald-600/35 bg-emerald-500/10 px-2.5 text-[11px] font-medium text-emerald-700 transition hover:bg-emerald-600 hover:text-white dark:text-emerald-300"
                      >
                        {approvingId === mem.memory_id ? (
                          <Loader2 className="h-3 w-3 animate-spin" />
                        ) : (
                          <CheckCircle2 className="h-3 w-3" />
                        )}
                        <span>{t('memoriesApproveBtn')}</span>
                      </button>
                    </div>
                  ) : null}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
