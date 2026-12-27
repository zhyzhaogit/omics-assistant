import { AtSign, FileOutput, FolderInput } from 'lucide-react';
import { useI18n } from '../../i18n';
import { cn } from '../../lib/utils';
import type { MentionCandidate } from './composerUtils';

export interface MentionPopoverProps {
  popoverVert: string;
  allMentionCandidates: MentionCandidate[];
  filteredMentions: MentionCandidate[];
  activeIndex: number;
  setActiveIndex: (idx: number) => void;
  onSelectMention: (item: MentionCandidate) => void;
}

export function MentionPopover({
  popoverVert,
  allMentionCandidates,
  filteredMentions,
  activeIndex,
  setActiveIndex,
  onSelectMention,
}: MentionPopoverProps) {
  const { t } = useI18n();

  return (
    <div
      data-testid="mention-popover"
      role="listbox"
      aria-label={t('mentionPopoverTitle')}
      className={cn('oa-box absolute left-0 right-0 z-40 overflow-hidden rounded-xl bg-popover shadow-xl', popoverVert)}
    >
      <div className="flex items-center justify-between border-b border-border/15 bg-sidebar/70 px-3 py-1.5 text-[11px]">
        <span className="flex items-center gap-1.5 font-medium text-foreground">
          <AtSign className="h-3.5 w-3.5 text-primary-text" aria-hidden="true" />
          {t('mentionPopoverTitle')}
        </span>
        <span className="text-muted-foreground">{t('mentionHint')}</span>
      </div>
      <div className="max-h-56 overflow-y-auto py-1">
        {allMentionCandidates.length === 0 ? (
          <div className="px-3 py-3 text-center text-[12px] text-muted-foreground">{t('mentionEmptySession')}</div>
        ) : filteredMentions.length === 0 ? (
          <div className="px-3 py-3 text-center text-[12px] text-muted-foreground">{t('mentionNoMatch')}</div>
        ) : (
          filteredMentions.map((item, idx) => {
            const isActive = idx === activeIndex;
            const GroupIcon = item.group === 'input' ? FolderInput : FileOutput;
            return (
              <button
                key={item.path}
                type="button"
                role="option"
                aria-selected={isActive}
                title={item.path}
                data-testid="mention-option"
                onMouseEnter={() => setActiveIndex(idx)}
                onMouseDown={(event) => {
                  event.preventDefault();
                  onSelectMention(item);
                }}
                className={cn(
                  'flex w-full cursor-pointer items-center justify-between gap-2 px-3 py-1.5 text-left text-[12.5px] transition',
                  isActive ? 'bg-accent text-accent-foreground' : 'text-foreground hover:bg-sidebar-accent',
                )}
              >
                <div className="flex min-w-0 items-center gap-2">
                  <GroupIcon
                    className={cn(
                      'h-3.5 w-3.5 shrink-0',
                      item.group === 'input' ? 'text-muted-foreground' : 'text-primary-text',
                    )}
                    aria-hidden="true"
                  />
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5 font-mono text-[12px] font-medium">
                      <span className="truncate">{item.name}</span>
                      {item.runTag ? <span className="shrink-0 text-[10.5px]">{item.runTag}</span> : null}
                    </div>
                    {item.path !== item.name ? (
                      <div className="truncate font-mono text-[10.5px] text-muted-foreground">{item.path}</div>
                    ) : null}
                  </div>
                </div>
                <span
                  className={cn(
                    'shrink-0 rounded-full px-2 py-0.5 text-[10px] font-medium',
                    item.group === 'input' ? 'bg-muted text-muted-foreground' : 'bg-primary/35 text-foreground',
                  )}
                >
                  {item.group === 'input' ? t('mentionInputGroup') : t('mentionArtifactGroup')}
                </span>
              </button>
            );
          })
        )}
      </div>
    </div>
  );
}
