import { type ChangeEvent, useCallback, useEffect, useRef, useState } from 'react';
import { ArrowDownToLine, Download, FolderOpen, HardDrive, Loader2, Trash2, Upload } from 'lucide-react';
import { ApiStatusError, fusionClient, type ApiProjectFile } from '../../api/fusionClient';
import { useOmicsStore } from '../../store/useOmicsStore';
import { mapFileToArtifact } from '../../store/storeHelpers';
import { useUiStore } from '../../store/uiStore';
import { useI18n } from '../../i18n';
import { cn, formatBytes } from '../../lib/utils';

interface ProjectDrivePanelProps {
  projectId: string;
  activeSessionId?: string | null;
  compact?: boolean;
}

export function ProjectDrivePanel(props: ProjectDrivePanelProps) {
  return <ProjectDriveContents key={props.projectId} {...props} />;
}

function ProjectDriveContents({ projectId, activeSessionId, compact = false }: ProjectDrivePanelProps) {
  const { t } = useI18n();
  const pushToast = useUiStore((state) => state.pushToast);
  const openDialog = useUiStore((state) => state.openDialog);

  const [category, setCategory] = useState<'all' | 'uploads' | 'results'>('all');
  const [files, setFiles] = useState<ApiProjectFile[]>([]);
  const [loading, setLoading] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [revision, setRevision] = useState(0);
  const loadSeqRef = useRef(0);

  const loadFiles = useCallback(async () => {
    if (!projectId) return;
    const seq = ++loadSeqRef.current;
    setLoading(true);
    try {
      const list = await fusionClient.listProjectFiles(projectId, category === 'all' ? undefined : category);
      if (loadSeqRef.current !== seq) return;
      setFiles(list.filter((file) => file.project_id === projectId));
    } catch (err) {
      if (loadSeqRef.current !== seq) return;
      pushToast(t('toastActionFailed', { message: err instanceof Error ? err.message : String(err) }), 'error');
    } finally {
      if (loadSeqRef.current === seq) {
        setLoading(false);
      }
    }
  }, [projectId, category, pushToast, t]);

  useEffect(() => {
    void loadFiles();
    return () => {
      loadSeqRef.current += 1;
    };
  }, [loadFiles, revision]);

  const handleUpload = async (event: ChangeEvent<HTMLInputElement>) => {
    const selected = event.target.files?.[0];
    event.target.value = '';
    if (!selected || !projectId) return;
    setUploading(true);
    try {
      const targetCat = category === 'results' ? 'results' : 'uploads';
      await fusionClient.uploadProjectFile(projectId, selected, targetCat, false);
      if (!fileInputRef.current) return;
      pushToast(t('driveUploaded', { name: selected.name }), 'success');
      setRevision((current) => current + 1);
    } catch (err) {
      if (!fileInputRef.current) return;
      pushToast(
        err instanceof ApiStatusError && err.status === 409
          ? t('driveFileConflict', { name: selected.name })
          : t('toastActionFailed', { message: err instanceof Error ? err.message : String(err) }),
        'error',
      );
    } finally {
      setUploading(false);
    }
  };

  const handleAttachToTask = async (file: ApiProjectFile) => {
    const isCurrentTask = () => {
      const state = useOmicsStore.getState();
      return fileInputRef.current && state.activeProjectId === projectId && state.activeSessionId === activeSessionId;
    };
    if (!activeSessionId || !isCurrentTask()) return;
    setBusyId(file.id);
    try {
      const imported = await fusionClient.importProjectFileToSession(activeSessionId, file.id, false);
      if (!isCurrentTask()) return;
      const mapped = mapFileToArtifact(imported);
      useOmicsStore.setState((state) => ({
        cloudFiles: [mapped, ...state.cloudFiles.filter((item) => item.id !== mapped.id && item.path !== mapped.path)],
      }));
      pushToast(t('driveAttachSuccess', { name: file.name }), 'success');
    } catch (err) {
      if (!isCurrentTask()) return;
      pushToast(
        err instanceof ApiStatusError && err.status === 409
          ? t('taskFileConflict', { name: file.name })
          : t('toastActionFailed', { message: err instanceof Error ? err.message : String(err) }),
        'error',
      );
    } finally {
      setBusyId(null);
    }
  };

  const handleDelete = (file: ApiProjectFile) => {
    openDialog({
      kind: 'confirm',
      title: t('commonDelete'),
      message: t('driveDeleteConfirm', { name: file.name }),
      confirmLabel: t('commonDelete'),
      destructive: true,
      onConfirm: () => {
        void (async () => {
          setBusyId(file.id);
          try {
            await fusionClient.deleteProjectFile(projectId, file.id);
            pushToast(t('driveDeleted', { name: file.name }), 'success');
            setRevision((current) => current + 1);
          } catch (err) {
            pushToast(t('toastActionFailed', { message: err instanceof Error ? err.message : String(err) }), 'error');
          } finally {
            setBusyId(null);
          }
        })();
      },
    });
  };

  return (
    <section
      data-testid="project-drive-panel"
      className={cn(compact ? 'space-y-2.5 text-[12px]' : 'rounded-2xl border border-border/20 bg-card p-5 space-y-4')}
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        {!compact ? (
          <div className="flex items-start gap-2.5">
            <HardDrive className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
            <div>
              <h2 className="font-serif text-[20px] leading-snug text-foreground">{t('driveTitle')}</h2>
              <p className="text-[12.5px] text-muted-foreground">{t('driveSubtitle')}</p>
            </div>
          </div>
        ) : (
          <div className="flex items-center gap-1">
            {(['all', 'uploads', 'results'] as const).map((tab) => (
              <button
                key={tab}
                type="button"
                onClick={() => setCategory(tab)}
                className={cn(
                  'rounded-full px-2 py-0.5 text-[11px] transition-colors',
                  category === tab
                    ? 'bg-accent font-medium text-foreground'
                    : 'text-muted-foreground hover:bg-sidebar-accent hover:text-foreground',
                )}
              >
                {tab === 'all' ? t('driveTabAll') : tab === 'uploads' ? t('driveTabUploads') : t('driveTabResults')}
              </button>
            ))}
          </div>
        )}
        <div className="flex items-center gap-2">
          <input ref={fileInputRef} type="file" className="hidden" onChange={(e) => void handleUpload(e)} />
          <button
            type="button"
            disabled={uploading}
            onClick={() => fileInputRef.current?.click()}
            className={cn(
              'inline-flex items-center gap-1.5 rounded-full border border-border bg-primary font-medium text-primary-foreground transition hover:brightness-95 disabled:opacity-50',
              compact ? 'h-6 px-2.5 text-[11px]' : 'h-8 px-3.5 text-[12px]',
            )}
          >
            {uploading ? <Loader2 className="h-3 w-3 animate-spin" /> : <Upload className="h-3 w-3" />}
            <span>{t('driveUploadBtn')}</span>
          </button>
        </div>
      </div>

      {!compact ? (
        <div className="flex items-center gap-1.5">
          {(['all', 'uploads', 'results'] as const).map((tab) => (
            <button
              key={tab}
              type="button"
              onClick={() => setCategory(tab)}
              className={cn(
                'rounded-full px-3 py-1 text-[12px] transition-colors',
                category === tab
                  ? 'bg-accent font-medium text-foreground'
                  : 'text-muted-foreground hover:bg-sidebar-accent hover:text-foreground',
              )}
            >
              {tab === 'all' ? t('driveTabAll') : tab === 'uploads' ? t('driveTabUploads') : t('driveTabResults')}
            </button>
          ))}
        </div>
      ) : null}

      {loading ? (
        <div className="flex items-center gap-2 py-6 text-[12.5px] text-muted-foreground">
          <Loader2 className="h-3.5 w-3.5 animate-spin" />
          <span>{t('commonLoading')}</span>
        </div>
      ) : files.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-border/25 py-8 text-center text-[12.5px] text-muted-foreground">
          <FolderOpen className="mb-2 h-5 w-5 text-muted-foreground/60" />
          <span>{t('driveEmpty')}</span>
        </div>
      ) : (
        <ul className="divide-y divide-border/15 rounded-xl border border-border/15">
          {files.map((file) => (
            <li
              key={file.id}
              className={cn(
                compact
                  ? 'flex flex-col items-stretch gap-1.5 px-2.5 py-2 text-[12px]'
                  : 'flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5 text-[12.5px]',
              )}
            >
              <div className={cn('min-w-0', compact ? 'w-full' : 'min-w-[160px] flex-1')}>
                <div className="flex items-center gap-2">
                  <span className="truncate font-mono font-medium text-foreground" title={file.name}>
                    {file.name}
                  </span>
                  <span className="shrink-0 rounded-full bg-sidebar px-2 py-0.5 font-mono text-[10px] uppercase text-muted-foreground">
                    {file.category}
                  </span>
                </div>
                {!compact ? (
                  <div className="mt-0.5 flex items-center gap-2 font-mono text-[10.5px] text-muted-foreground">
                    <span>{formatBytes(file.size_bytes)}</span>
                    {file.source_session_id ? (
                      <span>
                        · {t('driveFromTask')} {file.source_session_id.slice(-8)}
                      </span>
                    ) : null}
                  </div>
                ) : null}
              </div>
              <div className={cn('flex items-center gap-1', compact && 'justify-between')}>
                {compact ? (
                  <span className="truncate font-mono text-[10.5px] text-muted-foreground">
                    {formatBytes(file.size_bytes)}
                    {file.source_session_id ? ` · ${t('driveFromTask')} ${file.source_session_id.slice(-8)}` : ''}
                  </span>
                ) : null}
                <div className="flex shrink-0 items-center gap-1">
                  {activeSessionId ? (
                    <button
                      type="button"
                      disabled={busyId === file.id}
                      onClick={() => void handleAttachToTask(file)}
                      className="inline-flex h-7 items-center gap-1 rounded-full border border-border/25 px-2.5 text-[11px] font-medium text-foreground transition hover:bg-sidebar-accent"
                    >
                      <ArrowDownToLine className="h-3 w-3" />
                      <span>{t('driveAttachBtn')}</span>
                    </button>
                  ) : null}
                  <a
                    href={fusionClient.projectFileContentUrl(projectId, file.id)}
                    download={file.name}
                    className="inline-flex h-7 w-7 items-center justify-center rounded-full text-muted-foreground transition hover:bg-sidebar-accent hover:text-foreground"
                    aria-label={t('download')}
                  >
                    <Download className="h-3.5 w-3.5" />
                  </a>
                  <button
                    type="button"
                    disabled={busyId === file.id}
                    onClick={() => handleDelete(file)}
                    className="inline-flex h-7 w-7 items-center justify-center rounded-full text-muted-foreground transition hover:bg-destructive/10 hover:text-destructive"
                    aria-label={t('commonDelete')}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
