import { Plus, Slash, Trash2 } from 'lucide-react';
import type { PromptTemplate } from '../../store/useOmicsStore';
import { useI18n } from '../../i18n';
import { cn } from '../../lib/utils';

export interface TemplateCommandPopoverProps {
  popoverVert: string;
  isCreatingTemplate: boolean;
  setIsCreatingTemplate: (updater: boolean | ((prev: boolean) => boolean)) => void;
  newTemplateTitle: string;
  setNewTemplateTitle: (value: string) => void;
  newTemplatePrompt: string;
  setNewTemplatePrompt: (value: string) => void;
  isSavingTemplate: boolean;
  onSaveNewTemplate: () => void;
  isLoadingTemplates: boolean;
  filteredTemplates: PromptTemplate[];
  activeIndex: number;
  setActiveIndex: (idx: number) => void;
  onSelectTemplate: (template: PromptTemplate) => void;
  onDeleteTemplate: (templateId: string) => void;
}

export function TemplateCommandPopover({
  popoverVert,
  isCreatingTemplate,
  setIsCreatingTemplate,
  newTemplateTitle,
  setNewTemplateTitle,
  newTemplatePrompt,
  setNewTemplatePrompt,
  isSavingTemplate,
  onSaveNewTemplate,
  isLoadingTemplates,
  filteredTemplates,
  activeIndex,
  setActiveIndex,
  onSelectTemplate,
  onDeleteTemplate,
}: TemplateCommandPopoverProps) {
  const { t } = useI18n();

  return (
    <div
      data-testid="slash-template-popover"
      role="listbox"
      aria-label={t('slashPopoverTitle')}
      className={cn(
        'oa-box absolute left-0 right-0 z-40 overflow-hidden rounded-xl bg-popover shadow-xl',
        popoverVert,
      )}
    >
      <div className="flex items-center justify-between border-b border-border/15 bg-sidebar/70 px-3 py-1.5 text-[11px]">
        <span className="flex items-center gap-1.5 font-medium text-foreground">
          <Slash className="h-3.5 w-3.5 text-primary-text" aria-hidden="true" />
          {t('slashPopoverTitle')}
        </span>
        <div className="flex items-center gap-2">
          <span className="hidden text-muted-foreground sm:inline">{t('slashHint')}</span>
          <button
            type="button"
            data-testid="template-create-toggle"
            onClick={() => setIsCreatingTemplate((prev) => !prev)}
            className="inline-flex cursor-pointer items-center gap-1 rounded-md border border-border/25 bg-card px-2 py-0.5 text-[11px] font-medium text-foreground transition hover:bg-sidebar-accent"
          >
            <Plus className="h-3 w-3" aria-hidden="true" />
            <span>{isCreatingTemplate ? t('slashCancelCreate') : t('slashNewTemplate')}</span>
          </button>
        </div>
      </div>

      {isCreatingTemplate ? (
        <div
          data-testid="template-create-form"
          className="space-y-2 border-b border-border/15 bg-muted/50 p-3"
        >
          <input
            type="text"
            data-testid="template-title-input"
            value={newTemplateTitle}
            onChange={(event) => setNewTemplateTitle(event.target.value)}
            placeholder={t('slashTitlePlaceholder')}
            className="w-full rounded-md border border-border/30 bg-background px-2.5 py-1.5 text-[12px] text-foreground placeholder:text-muted-foreground outline-none focus:border-border"
          />
          <textarea
            data-testid="template-prompt-input"
            rows={2}
            value={newTemplatePrompt}
            onChange={(event) => setNewTemplatePrompt(event.target.value)}
            placeholder={t('slashPromptPlaceholder')}
            className="w-full resize-none rounded-md border border-border/30 bg-background px-2.5 py-1.5 text-[12px] text-foreground placeholder:text-muted-foreground outline-none focus:border-border"
          />
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setIsCreatingTemplate(false)}
              className="cursor-pointer rounded-md px-2.5 py-1 text-[11.5px] text-muted-foreground hover:bg-sidebar-accent hover:text-foreground"
            >
              {t('slashCancelCreate')}
            </button>
            <button
              type="button"
              data-testid="template-save-submit"
              disabled={isSavingTemplate || !newTemplateTitle.trim() || !newTemplatePrompt.trim()}
              onClick={onSaveNewTemplate}
              className="cursor-pointer rounded-md border border-border bg-primary px-3 py-1 text-[11.5px] font-medium text-primary-foreground transition hover:brightness-95 disabled:opacity-50"
            >
              {t('slashSaveSubmit')}
            </button>
          </div>
        </div>
      ) : null}

      <div className="max-h-60 overflow-y-auto py-1">
        {isLoadingTemplates && filteredTemplates.length === 0 ? (
          <div className="px-3 py-3 text-center text-[12px] text-muted-foreground">
            {t('slashLoading')}
          </div>
        ) : filteredTemplates.length === 0 ? (
          <div className="px-3 py-3 text-center text-[12px] text-muted-foreground">
            {t('slashNoMatch')}
          </div>
        ) : (
          filteredTemplates.map((template, idx) => {
            const isActive = idx === activeIndex;
            return (
              <div
                key={template.id}
                role="option"
                aria-selected={isActive}
                data-testid="slash-template-option"
                onMouseEnter={() => setActiveIndex(idx)}
                onMouseDown={(event) => {
                  if ((event.target as HTMLElement).closest('button[data-delete-template]')) {
                    return;
                  }
                  event.preventDefault();
                  onSelectTemplate(template);
                }}
                className={cn(
                  'flex w-full cursor-pointer items-start justify-between gap-2 px-3 py-2 text-left transition',
                  isActive
                    ? 'bg-accent text-accent-foreground'
                    : 'text-foreground hover:bg-sidebar-accent',
                )}
              >
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-1.5">
                    <span className="truncate text-[12.5px] font-medium text-foreground">
                      {template.title}
                    </span>
                    <span
                      className={cn(
                        'shrink-0 rounded-full px-1.5 py-0.5 text-[10px] font-medium',
                        template.isBuiltin
                          ? 'bg-muted text-muted-foreground'
                          : 'bg-primary/35 text-foreground',
                      )}
                    >
                      {template.isBuiltin ? t('slashBuiltinBadge') : t('slashCustomBadge')}
                    </span>
                  </div>
                  <p className="mt-0.5 line-clamp-1 text-[11px] text-muted-foreground">
                    {template.description || template.prompt}
                  </p>
                </div>
                {!template.isBuiltin ? (
                  <button
                    type="button"
                    data-delete-template="true"
                    data-testid="template-delete-btn"
                    aria-label={t('slashDeleteTemplateAria', { title: template.title })}
                    title={t('slashDeleteTemplateAria', { title: template.title })}
                    onClick={(event) => {
                      event.stopPropagation();
                      onDeleteTemplate(template.id);
                    }}
                    className="mt-0.5 shrink-0 cursor-pointer rounded p-1 text-muted-foreground transition hover:bg-destructive/10 hover:text-destructive"
                  >
                    <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                ) : null}
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}
