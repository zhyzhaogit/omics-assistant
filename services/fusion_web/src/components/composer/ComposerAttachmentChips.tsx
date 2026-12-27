import { FileText, Sparkles, X } from 'lucide-react';
import { selectionIssue, type skillChoices } from '../../lib/skills';
import { useUiStore } from '../../store/uiStore';
import type { ArtifactAnchor } from '../../store/useOmicsStore';
import { useI18n } from '../../i18n';
import { cn } from '../../lib/utils';

export interface ComposerAttachmentChipsProps {
  selectedSkills: string[];
  availableSkills?: ReturnType<typeof skillChoices>;
  catalogError?: string;
  loadFailed: boolean;
  onToggleSkill: (skillId: string) => void;
  artifactAnchors: (ArtifactAnchor & { runTag?: string })[];
  onRemoveArtifactAnchor: (path: string) => void;
  onClearArtifactAnchors: () => void;
  pendingAttachments: string[];
  onRemovePendingAttachment: (path: string) => void;
}

export function ComposerAttachmentChips({
  selectedSkills,
  availableSkills,
  catalogError,
  loadFailed,
  onToggleSkill,
  artifactAnchors,
  onRemoveArtifactAnchor,
  onClearArtifactAnchors,
  pendingAttachments,
  onRemovePendingAttachment,
}: ComposerAttachmentChipsProps) {
  const { t } = useI18n();
  const customIds = useUiStore((state) => state.selectedCustomIds);

  return (
    <>
      {selectedSkills.length > 0 ? (
        <div
          data-testid="selected-skills-bar"
          className="flex max-h-32 flex-wrap items-center gap-1.5 overflow-y-auto overscroll-contain px-3.5 pt-2.5 text-[11.5px]"
        >
          <span className="select-none font-medium text-muted-foreground">{t('composerSelectedSkillsLabel')}</span>
          {loadFailed && <span role="alert">{t('skillsLoadFailed')}</span>}
          {selectedSkills.map((skillId) => {
            const found = availableSkills?.find((item) => item.id === skillId);
            const issue = availableSkills && selectionIssue(skillId, found, customIds, catalogError);
            const label = issue === 'skillsReplaced' ? skillId : (found?.name ?? skillId);
            return (
              <span
                key={skillId}
                className={cn(
                  'inline-flex max-w-full items-center gap-1 rounded-xl border py-0.5 pl-2 pr-1 text-[11px] font-medium',
                  issue || loadFailed
                    ? 'border-amber-500/40 bg-amber-500/10'
                    : 'border-emerald-500/35 bg-emerald-500/10 text-emerald-900 dark:text-emerald-200',
                )}
              >
                <Sparkles className="h-3 w-3 shrink-0" aria-hidden="true" />
                <span className="break-all">
                  {label}
                  {issue && ` · ${t(issue, { message: catalogError ?? '' })}`}
                </span>
                <button
                  type="button"
                  aria-label={t('skillsRemove', { name: label })}
                  onClick={() => onToggleSkill(skillId)}
                  className="cursor-pointer rounded-full p-0.5 opacity-70 transition hover:bg-background/60 hover:opacity-100"
                >
                  <X className="h-3 w-3" aria-hidden="true" />
                </button>
              </span>
            );
          })}
        </div>
      ) : null}

      {artifactAnchors.length > 0 ? (
        <div
          data-testid="artifact-anchors-bar"
          className="flex flex-wrap items-center gap-1.5 px-3.5 pt-2.5 text-[11.5px]"
        >
          <span className="select-none font-medium text-muted-foreground">{t('artifactAnchorsLabel')}</span>
          {artifactAnchors.map((anchor) => {
            const name = anchor.runTag ? `${anchor.name} ${anchor.runTag}` : anchor.name;
            const removeLabel = t('removeArtifactAnchorAria', { name });
            return (
              <span
                key={anchor.path}
                data-testid="artifact-anchor-chip"
                title={anchor.path}
                className={cn(
                  'inline-flex max-w-[min(100%,260px)] items-center gap-1 rounded-full border py-0.5 pl-2 pr-1 text-[11px] font-medium',
                  anchor.kind === 'task'
                    ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-900 dark:text-emerald-200'
                    : 'border-border/25 bg-accent text-accent-foreground',
                )}
              >
                <FileText className="h-3 w-3 shrink-0" aria-hidden="true" />
                <span className="truncate font-mono">{anchor.name}</span>
                {anchor.runTag ? <span className="shrink-0 font-mono text-[10.5px]">{anchor.runTag}</span> : null}
                <button
                  type="button"
                  data-testid="remove-artifact-anchor"
                  aria-label={removeLabel}
                  title={removeLabel}
                  onClick={() => onRemoveArtifactAnchor(anchor.path)}
                  className="shrink-0 cursor-pointer rounded-full p-0.5 opacity-70 transition hover:bg-background/60 hover:opacity-100"
                >
                  <X className="h-3 w-3" aria-hidden="true" />
                </button>
              </span>
            );
          })}
          {artifactAnchors.length > 1 ? (
            <button
              type="button"
              data-testid="clear-artifact-anchors"
              onClick={onClearArtifactAnchors}
              className="cursor-pointer text-[11px] text-muted-foreground underline-offset-2 hover:text-foreground hover:underline"
            >
              {t('clearArtifactAnchors')}
            </button>
          ) : null}
        </div>
      ) : null}

      {pendingAttachments.length > 0 ? (
        <div className="flex flex-wrap items-center gap-2 px-3.5 pt-2.5 text-[12px] text-muted-foreground">
          <span className="font-medium text-foreground">{t('pendingAttachments')}</span>
          {pendingAttachments.map((attachment) => (
            <span
              key={attachment}
              title={attachment}
              className="inline-flex max-w-[240px] items-center gap-1 rounded-md border border-border/25 bg-muted py-0.5 pl-2 pr-1 font-mono text-[11px] text-foreground"
            >
              <span className="truncate">{attachment}</span>
              <button
                type="button"
                data-testid="remove-pending-attachment"
                aria-label={t('removeAttachmentAria', { name: attachment })}
                title={t('removeAttachmentAria', { name: attachment })}
                onClick={() => onRemovePendingAttachment(attachment)}
                className="cursor-pointer rounded p-0.5 text-muted-foreground transition hover:bg-sidebar-accent hover:text-foreground"
              >
                <X className="h-3 w-3" aria-hidden="true" />
              </button>
            </span>
          ))}
        </div>
      ) : null}
    </>
  );
}
