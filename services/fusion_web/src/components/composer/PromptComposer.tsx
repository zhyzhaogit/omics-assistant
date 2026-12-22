import {
  type ChangeEvent,
  type DragEvent,
  type FormEvent,
  type KeyboardEvent,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import { useNavigate } from 'react-router-dom';
import {
  AtSign,
  Check,
  Compass,
  FileOutput,
  FileSearch,
  FileText,
  FlaskConical,
  FolderInput,
  Loader2,
  Minimize2,
  Package,
  Play,
  Plus,
  Send,
  Slash,
  SlidersHorizontal,
  Sparkles,
  Square,
  Trash2,
  Upload,
  X,
  Zap,
} from 'lucide-react';
import {
  isAwaitingStopConfirmation,
  type PromptTemplate,
  useOmicsStore,
} from '../../store/useOmicsStore';
import { fusionClient, type ApiSkillItem } from '../../api/fusionClient';
import { useUiStore } from '../../store/uiStore';
import { getEffectiveContextTokens } from '../../store/storeHelpers';
import { useI18n } from '../../i18n';
import { cn } from '../../lib/utils';
import {
  OMICS_CHIP_MIME,
  type DraggedOmicsChip,
} from '../layout/ProjectSidebar';

export interface PromptComposerProps {
  variant?: 'home' | 'thread';
  onSubmitted?: (info: { sessionId: string; projectId: string }) => void;
  placeholder?: string;
  autoFocus?: boolean;
  className?: string;
}

interface MentionTrigger {
  query: string;
  start: number;
  end: number;
}

interface MentionCandidate {
  id: string;
  name: string;
  path: string;
  kind?: string;
  group: 'input' | 'artifact';
}

function detectMentionTrigger(text: string, cursor: number): MentionTrigger | null {
  const safeCursor = Math.max(0, Math.min(cursor, text.length));
  const beforeCursor = text.slice(0, safeCursor);
  const match = /(^|\s)@([^\s@]*)$/.exec(beforeCursor);
  if (!match) return null;
  const query = match[2] ?? '';
  const start = safeCursor - query.length - 1;
  return { query, start, end: safeCursor };
}

function fuzzyScore(rawQuery: string, rawTarget: string): number {
  const query = rawQuery.trim().toLowerCase();
  if (!query) return 100;
  const target = rawTarget.toLowerCase();
  if (!target) return 0;
  const substringIndex = target.indexOf(query);
  if (substringIndex !== -1) {
    return 200 - substringIndex;
  }
  let qIndex = 0;
  let gaps = 0;
  let prevMatch = -1;
  for (let i = 0; i < target.length && qIndex < query.length; i += 1) {
    if (target[i] === query[qIndex]) {
      if (prevMatch !== -1 && i > prevMatch + 1) {
        gaps += i - prevMatch - 1;
      }
      prevMatch = i;
      qIndex += 1;
    }
  }
  if (qIndex === query.length) {
    return Math.max(1, 50 - gaps);
  }
  return 0;
}

function formatCompactCount(tokens: number): string {
  if (!Number.isFinite(tokens) || tokens <= 0) return '0';
  if (tokens < 1000) return String(Math.round(tokens));
  if (tokens < 1_000_000) return `${(tokens / 1000).toFixed(1)}k`;
  return `${(tokens / 1_000_000).toFixed(2)}M`;
}

export function PromptComposer({
  variant = 'thread',
  onSubmitted,
  placeholder,
  autoFocus = false,
  className,
}: PromptComposerProps) {
  const navigate = useNavigate();
  const { t } = useI18n();
  const historyBrowsingRef = useRef(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const addMenuRef = useRef<HTMLDivElement | null>(null);
  const runMenuRef = useRef<HTMLDivElement | null>(null);
  const pendingSelectionRef = useRef<number | null>(null);
  const lastStopProofKeyRef = useRef<string | null>(null);
  const hasInitializedStopProofRef = useRef(false);

  const draft = useOmicsStore((state) => state.composerDraft);
  const storePrefill = useOmicsStore((state) => state.composerPrefill);
  const clearStorePrefill = useOmicsStore((state) => state.clearComposerPrefill);
  const pendingAttachments = useOmicsStore((state) => state.pendingMessageFiles);
  const removePendingMessageFile = useOmicsStore((state) => state.removePendingMessageFile);
  const artifactAnchors = useOmicsStore((state) => state.artifactAnchors);
  const inputFocusNonce = useOmicsStore((state) => state.inputFocusNonce);
  const addArtifactAnchor = useOmicsStore((state) => state.addArtifactAnchor);
  const removeArtifactAnchor = useOmicsStore((state) => state.removeArtifactAnchor);
  const clearArtifactAnchors = useOmicsStore((state) => state.clearArtifactAnchors);
  const cloudFiles = useOmicsStore((state) => state.cloudFiles);
  const artifacts = useOmicsStore((state) => state.artifacts);
  const templates = useOmicsStore((state) => state.templates);
  const isLoadingTemplates = useOmicsStore((state) => state.isLoadingTemplates);
  const loadTemplates = useOmicsStore((state) => state.loadTemplates);
  const createCustomTemplate = useOmicsStore((state) => state.createCustomTemplate);
  const deleteCustomTemplate = useOmicsStore((state) => state.deleteCustomTemplate);
  const telemetry = useOmicsStore((state) => state.telemetry);
  const capabilities = useOmicsStore((state) => state.capabilities);
  const isCompactingContext = useOmicsStore((state) => state.isCompactingContext);
  const compactCurrentSession = useOmicsStore((state) => state.compactCurrentSession);
  const executionMode = useOmicsStore((state) => state.executionMode);
  const setExecutionMode = useOmicsStore((state) => state.setExecutionMode);
  const setDraft = useOmicsStore((state) => state.setComposerDraft);
  const submitMessage = useOmicsStore((state) => state.submitMessage);
  const startNewSession = useOmicsStore((state) => state.startNewSession);
  const stopStreaming = useOmicsStore((state) => state.stopStreaming);
  const uploadCloudFiles = useOmicsStore((state) => state.uploadCloudFiles);
  const recallPreviousComposerHistory = useOmicsStore(
    (state) => state.recallPreviousComposerHistory,
  );
  const recallNextComposerHistory = useOmicsStore(
    (state) => state.recallNextComposerHistory,
  );
  const composerHistory = useOmicsStore((state) => state.composerHistory);
  const isBrowsingComposerHistory = useOmicsStore(
    (state) => state.composerHistoryCursor !== null,
  );
  const isStreaming = useOmicsStore((state) => state.isStreaming);
  const isStopping = useOmicsStore(isAwaitingStopConfirmation);
  const latestStopProof = useOmicsStore((state) => state.latestStopProof);
  const hasMessages = useOmicsStore((state) => state.messages.length > 0);
  const prevFocusNonceRef = useRef(inputFocusNonce);

  const uiPrefill = useUiStore((state) => state.composerPrefill);
  const clearUiPrefill = useUiStore((state) => state.clearComposerPrefill);
  const setPackagesModalOpen = useUiStore((state) => state.setPackagesModalOpen);
  const setMoleculeStudioOpen = useUiStore((state) => state.setMoleculeStudioOpen);
  const selectedSkills = useUiStore((state) => state.selectedSkills);
  const toggleSelectedSkill = useUiStore((state) => state.toggleSelectedSkill);
  const selectedModelProfileId = useUiStore((state) => state.selectedModelProfileId);
  const setSelectedModelProfileId = useUiStore((state) => state.setSelectedModelProfileId);
  const modelProfiles = capabilities?.runtime?.model_profiles ?? [];

  const [skillPickerOpen, setSkillPickerOpen] = useState(false);
  const [availableSkills, setAvailableSkills] = useState<ApiSkillItem[]>([]);
  const [loadingSkills, setLoadingSkills] = useState(false);

  const loadEnabledSkills = async () => {
    setLoadingSkills(true);
    try {
      const res = await fusionClient.listSkills();
      const builtins = res.builtin_skills.filter((item) => item.enabled);
      const custom = res.user_skills
        .filter((item) => item.enabled)
        .map((item) => ({ ...item, id: `custom:${item.slug}` }));
      setAvailableSkills([...custom, ...builtins]);
    } catch {
      setAvailableSkills([]);
    } finally {
      setLoadingSkills(false);
    }
  };

  useEffect(() => {
    if (selectedSkills.length === 0) return;
    const missingName = selectedSkills.some((id) => !availableSkills.some((item) => item.id === id));
    if (missingName && !loadingSkills) {
      void loadEnabledSkills();
    }
    // Only fetch when selection introduces an unresolved skill id.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedSkills]);
  const pushToast = useUiStore((state) => state.pushToast);

  const [cursorPos, setCursorPos] = useState<number>(draft.length);
  const [dismissedPopoverDraft, setDismissedPopoverDraft] = useState<string | null>(null);
  const [activeIndex, setActiveIndex] = useState(0);
  const [isCreatingTemplate, setIsCreatingTemplate] = useState(false);
  const [newTemplateTitle, setNewTemplateTitle] = useState('');
  const [newTemplatePrompt, setNewTemplatePrompt] = useState('');
  const [isSavingTemplate, setIsSavingTemplate] = useState(false);
  const [addMenuOpen, setAddMenuOpen] = useState(false);
  const [runMenuOpen, setRunMenuOpen] = useState(false);
  const [isDraggingOver, setIsDraggingOver] = useState(false);
  const prevSlashOpenRef = useRef(false);

  const popoverVert = variant === 'home' ? 'top-full mt-2' : 'bottom-full mb-2';

  const mentionTrigger = useMemo(() => {
    if (isStreaming || dismissedPopoverDraft === draft) return null;
    return detectMentionTrigger(draft, cursorPos);
  }, [draft, cursorPos, isStreaming, dismissedPopoverDraft]);

  const isSlashOpen = useMemo(() => {
    if (isStreaming || mentionTrigger !== null || dismissedPopoverDraft === draft) return false;
    return draft.startsWith('/') && !draft.includes('\n');
  }, [draft, isStreaming, mentionTrigger, dismissedPopoverDraft]);

  const slashQuery = isSlashOpen ? draft.slice(1).trim() : '';

  const allMentionCandidates = useMemo<MentionCandidate[]>(() => {
    const seen = new Set<string>();
    const combined: MentionCandidate[] = [];
    for (const file of cloudFiles) {
      const normalizedPath = (file.path || file.filename).trim();
      if (!normalizedPath || seen.has(normalizedPath)) continue;
      seen.add(normalizedPath);
      combined.push({
        id: file.id,
        name: file.filename,
        path: normalizedPath,
        kind: file.previewKind || file.type,
        group: 'input',
      });
    }
    for (const art of artifacts) {
      const normalizedPath = (art.path || art.filename).trim();
      if (!normalizedPath || seen.has(normalizedPath)) continue;
      seen.add(normalizedPath);
      combined.push({
        id: art.id,
        name: art.filename,
        path: normalizedPath,
        kind: art.previewKind || art.type,
        group: 'artifact',
      });
    }
    return combined;
  }, [cloudFiles, artifacts]);

  const filteredMentions = useMemo(() => {
    if (!mentionTrigger) return [];
    const query = mentionTrigger.query;
    return allMentionCandidates
      .map((candidate) => ({
        candidate,
        score: Math.max(
          fuzzyScore(query, candidate.name),
          fuzzyScore(query, candidate.path),
        ),
      }))
      .filter((entry) => entry.score > 0)
      .sort((a, b) => b.score - a.score)
      .map((entry) => entry.candidate);
  }, [allMentionCandidates, mentionTrigger]);

  const builtInSlashTemplates = useMemo<PromptTemplate[]>(
    () => [
      {
        id: 'builtin-review-results',
        title: t('reviewResultsAction'),
        description: t('reviewResultsPrompt').slice(0, 48),
        prompt: t('reviewResultsPrompt'),
        category: 'workflow',
        isBuiltin: true,
      },
      {
        id: 'builtin-organize-delivery',
        title: t('organizeDeliveryAction'),
        description: t('organizeDeliveryPrompt').slice(0, 48),
        prompt: t('organizeDeliveryPrompt'),
        category: 'workflow',
        isBuiltin: true,
      },
      {
        id: 'builtin-discuss-next-steps',
        title: t('discussNextStepsAction'),
        description: t('discussNextStepsPrompt').slice(0, 48),
        prompt: t('discussNextStepsPrompt'),
        category: 'workflow',
        isBuiltin: true,
      },
    ],
    [t],
  );

  const mergedTemplates = useMemo<PromptTemplate[]>(() => {
    const existingKeys = new Set(
      templates.map((item) => `${item.id}::${item.title.trim().toLowerCase()}`),
    );
    const existingTitles = new Set(templates.map((item) => item.title.trim().toLowerCase()));
    const extras = builtInSlashTemplates.filter(
      (item) =>
        !existingKeys.has(`${item.id}::${item.title.trim().toLowerCase()}`) &&
        !existingTitles.has(item.title.trim().toLowerCase()),
    );
    return [...templates, ...extras];
  }, [templates, builtInSlashTemplates]);

  const filteredTemplates = useMemo(() => {
    if (!isSlashOpen) return [];
    return mergedTemplates
      .map((template) => ({
        template,
        score: Math.max(
          fuzzyScore(slashQuery, template.title),
          fuzzyScore(slashQuery, template.description),
          fuzzyScore(slashQuery, template.category),
          fuzzyScore(slashQuery, template.prompt),
        ),
      }))
      .filter((entry) => entry.score > 0)
      .sort((a, b) => b.score - a.score)
      .map((entry) => entry.template);
  }, [mergedTemplates, isSlashOpen, slashQuery]);

  const contextWindowTokens = capabilities?.runtime?.context_window_tokens ?? null;
  const contextTokens = getEffectiveContextTokens(telemetry);
  const contextRatio =
    typeof contextWindowTokens === 'number' &&
    contextWindowTokens > 0 &&
    typeof contextTokens === 'number' &&
    contextTokens > 0
      ? contextTokens / contextWindowTokens
      : null;
  const showCompactionBar = contextRatio !== null && contextRatio > 0.75;
  const contextPercent = contextRatio !== null ? Math.min(100, Math.round(contextRatio * 100)) : 0;

  // Outside click / Escape closes popovers
  useEffect(() => {
    const onDown = (event: MouseEvent) => {
      const target = event.target as Node;
      if (addMenuRef.current && !addMenuRef.current.contains(target)) {
        setAddMenuOpen(false);
      }
      if (runMenuRef.current && !runMenuRef.current.contains(target)) {
        setRunMenuOpen(false);
      }
    };
    const onKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key === 'Escape') {
        setAddMenuOpen(false);
        setRunMenuOpen(false);
      }
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, []);

  // Toast durable Stop Proof receipt whenever a new stop completes
  useEffect(() => {
    const key = latestStopProof ? `${latestStopProof.runId}:${latestStopProof.timestamp}` : null;
    if (!hasInitializedStopProofRef.current) {
      hasInitializedStopProofRef.current = true;
      lastStopProofKeyRef.current = key;
      return;
    }
    if (!latestStopProof || !key || key === lastStopProofKeyRef.current) return;
    lastStopProofKeyRef.current = key;
    const message = latestStopProof.namespaceReset
      ? `${t('durableStopProofTitle')} · ${t('durableStopNamespaceReset')}`
      : `${t('durableStopProofTitle')} · ${t('durableStopTerminated')}`;
    pushToast(message, 'info');
  }, [latestStopProof, pushToast, t]);

  useEffect(() => {
    if (isSlashOpen && !prevSlashOpenRef.current) {
      void loadTemplates();
    }
    if (!isSlashOpen && prevSlashOpenRef.current) {
      setIsCreatingTemplate(false);
    }
    prevSlashOpenRef.current = isSlashOpen;
  }, [isSlashOpen, loadTemplates]);

  useEffect(() => {
    setActiveIndex(0);
  }, [mentionTrigger?.query, slashQuery, Boolean(mentionTrigger), isSlashOpen]);

  useLayoutEffect(() => {
    const pos = pendingSelectionRef.current;
    if (pos === null) return;
    pendingSelectionRef.current = null;
    const textarea = textareaRef.current;
    if (!textarea) return;
    try {
      textarea.setSelectionRange(pos, pos);
    } catch {
      // Ignore selection errors in non-interactive environments.
    }
  }, [draft]);

  // Consume uiStore.composerPrefill
  useEffect(() => {
    if (!uiPrefill) return;
    historyBrowsingRef.current = false;
    setDismissedPopoverDraft(null);
    setDraft(uiPrefill);
    setCursorPos(uiPrefill.length);
    const textarea = textareaRef.current;
    if (textarea) {
      textarea.focus();
      try {
        textarea.setSelectionRange(uiPrefill.length, uiPrefill.length);
      } catch {
        // Ignore selection errors in non-interactive environments.
      }
    }
    clearUiPrefill();
  }, [uiPrefill, clearUiPrefill, setDraft]);

  // Consume legacy omicsStore.composerPrefill
  useEffect(() => {
    if (!storePrefill) return;
    historyBrowsingRef.current = false;
    setDismissedPopoverDraft(null);
    if (useOmicsStore.getState().composerDraft !== storePrefill.text) {
      setDraft(storePrefill.text);
    }
    setCursorPos(storePrefill.text.length);
    const textarea = textareaRef.current;
    if (textarea) {
      textarea.focus();
      const len = storePrefill.text.length;
      try {
        textarea.setSelectionRange(len, len);
      } catch {
        // Ignore selection errors in non-interactive environments.
      }
    }
    clearStorePrefill();
  }, [storePrefill, clearStorePrefill, setDraft]);

  useEffect(() => {
    if (inputFocusNonce > prevFocusNonceRef.current) {
      textareaRef.current?.focus();
    }
    prevFocusNonceRef.current = inputFocusNonce;
  }, [inputFocusNonce]);

  useEffect(() => {
    const textarea = textareaRef.current;
    if (!textarea) return;
    textarea.style.height = 'auto';
    const minH = variant === 'home' ? 96 : 48;
    const maxH = variant === 'home' ? 220 : 180;
    const nextHeight = Math.min(Math.max(textarea.scrollHeight, minH), maxH);
    textarea.style.height = `${nextHeight}px`;
  }, [draft, variant]);

  function handleActionChipClick(prompt: string) {
    historyBrowsingRef.current = false;
    const next = draft.trim() ? `${draft}\n\n${prompt}` : prompt;
    setDraft(next);
    setCursorPos(next.length);
    textareaRef.current?.focus();
  }

  function handleSelectMention(item: MentionCandidate) {
    if (!mentionTrigger) return;
    const before = draft.slice(0, mentionTrigger.start);
    const after = draft.slice(mentionTrigger.end);
    const normalizedBefore =
      before.endsWith(' ') && after.startsWith(' ') ? before.slice(0, -1) : before;
    const nextDraft = `${normalizedBefore}${after}`;
    const nextCursor = normalizedBefore.length;
    historyBrowsingRef.current = false;
    setDraft(nextDraft);
    setCursorPos(nextCursor);
    setDismissedPopoverDraft(null);
    addArtifactAnchor({
      id: item.id,
      name: item.name,
      path: item.path,
      kind: item.kind,
    });
    window.requestAnimationFrame(() => {
      const textarea = textareaRef.current;
      if (!textarea) return;
      textarea.focus();
      try {
        textarea.setSelectionRange(nextCursor, nextCursor);
      } catch {
        // Ignore selection errors.
      }
    });
  }

  function handleSelectTemplate(template: PromptTemplate) {
    historyBrowsingRef.current = false;
    setDraft(template.prompt);
    setCursorPos(template.prompt.length);
    setDismissedPopoverDraft(null);
    setIsCreatingTemplate(false);
    window.requestAnimationFrame(() => {
      const textarea = textareaRef.current;
      if (!textarea) return;
      textarea.focus();
      const len = template.prompt.length;
      try {
        textarea.setSelectionRange(len, len);
      } catch {
        // Ignore selection errors.
      }
    });
  }

  async function handleSaveNewTemplate() {
    const title = newTemplateTitle.trim();
    const prompt = newTemplatePrompt.trim();
    if (!title || !prompt || isSavingTemplate) return;
    setIsSavingTemplate(true);
    try {
      const created = await createCustomTemplate({
        title,
        prompt,
        category: 'custom',
      });
      if (created) {
        setNewTemplateTitle('');
        setNewTemplatePrompt('');
        setIsCreatingTemplate(false);
      }
    } finally {
      setIsSavingTemplate(false);
    }
  }

  async function dispatchSubmit(rawText: string) {
    const trimmed = rawText.trim();
    if (!trimmed || isStreaming) return;

    if (variant === 'home') {
      const current = useOmicsStore.getState();
      if (current.activeSessionId && current.messages.length > 0) {
        startNewSession();
      }
    }

    let notified = false;
    const notifyOnce = () => {
      if (notified) return;
      const latest = useOmicsStore.getState();
      if (latest.activeSessionId) {
        notified = true;
        onSubmitted?.({
          sessionId: latest.activeSessionId,
          projectId: latest.activeProjectId,
        });
      }
    };

    await submitMessage(trimmed, undefined, variant === 'home' ? notifyOnce : undefined);

    if (variant === 'home' && !notified) {
      const latest = useOmicsStore.getState();
      if (latest.activeSessionId && !latest.errorMessage) {
        notifyOnce();
      }
    }
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isStreaming) {
      void stopStreaming();
      return;
    }
    void dispatchSubmit(draft);
  }

  function handleAttachmentChange(event: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.target.files ?? []);
    event.target.value = '';
    if (files.length === 0) return;
    void uploadCloudFiles(files).then((ok) => {
      if (ok) {
        pushToast(t('toastUploaded', { count: files.length }), 'success');
      } else {
        pushToast(t('toastUploadFailed'), 'error');
      }
    });
  }

  function handleDragOver(event: DragEvent<HTMLDivElement>) {
    const types = Array.from(event.dataTransfer?.types ?? []);
    if (types.includes(OMICS_CHIP_MIME) || types.includes('Files')) {
      event.preventDefault();
      event.dataTransfer.dropEffect = 'copy';
      if (!isDraggingOver) setIsDraggingOver(true);
    }
  }

  function handleDragLeave(event: DragEvent<HTMLDivElement>) {
    if (!event.currentTarget.contains(event.relatedTarget as Node)) {
      setIsDraggingOver(false);
    }
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    setIsDraggingOver(false);
    const chipRaw = event.dataTransfer?.getData(OMICS_CHIP_MIME);
    if (chipRaw) {
      event.preventDefault();
      try {
        const chip = JSON.parse(chipRaw) as DraggedOmicsChip;
        addArtifactAnchor({
          id: chip.kind === 'task' ? `task:${chip.id}` : chip.id,
          name: chip.name,
          path: chip.path,
          kind: chip.previewKind || chip.kind,
        });
        pushToast(
          chip.kind === 'task'
            ? t('composerTaskRefAdded', { title: chip.name })
            : t('viewerAnchorAdded', { name: chip.name }),
          'success',
        );
      } catch {
        // Ignore malformed drag payloads.
      }
      return;
    }
    const files = Array.from(event.dataTransfer?.files ?? []);
    if (files.length > 0) {
      event.preventDefault();
      void uploadCloudFiles(files).then((ok) => {
        if (ok) {
          pushToast(t('toastUploaded', { count: files.length }), 'success');
        } else {
          pushToast(t('toastUploadFailed'), 'error');
        }
      });
    }
  }

  function handleComposerKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (mentionTrigger) {
      if (event.key === 'Escape') {
        event.preventDefault();
        setDismissedPopoverDraft(draft);
        return;
      }
      if (filteredMentions.length > 0) {
        if (event.key === 'ArrowDown') {
          event.preventDefault();
          setActiveIndex((prev) => (prev + 1) % filteredMentions.length);
          return;
        }
        if (event.key === 'ArrowUp') {
          event.preventDefault();
          setActiveIndex(
            (prev) => (prev - 1 + filteredMentions.length) % filteredMentions.length,
          );
          return;
        }
        if (
          (event.key === 'Enter' && !event.ctrlKey && !event.metaKey && !event.shiftKey) ||
          event.key === 'Tab'
        ) {
          event.preventDefault();
          const chosen = filteredMentions[activeIndex] ?? filteredMentions[0];
          if (chosen) handleSelectMention(chosen);
          return;
        }
      }
    }

    if (isSlashOpen && !isCreatingTemplate) {
      if (event.key === 'Escape') {
        event.preventDefault();
        setDismissedPopoverDraft(draft);
        return;
      }
      if (filteredTemplates.length > 0) {
        if (event.key === 'ArrowDown') {
          event.preventDefault();
          setActiveIndex((prev) => (prev + 1) % filteredTemplates.length);
          return;
        }
        if (event.key === 'ArrowUp') {
          event.preventDefault();
          setActiveIndex(
            (prev) => (prev - 1 + filteredTemplates.length) % filteredTemplates.length,
          );
          return;
        }
        if (
          (event.key === 'Enter' && !event.ctrlKey && !event.metaKey && !event.shiftKey) ||
          event.key === 'Tab'
        ) {
          event.preventDefault();
          const chosen = filteredTemplates[activeIndex] ?? filteredTemplates[0];
          if (chosen) handleSelectTemplate(chosen);
          return;
        }
      }
    }

    if (event.key === 'Escape' && isStreaming) {
      event.preventDefault();
      void stopStreaming();
      return;
    }
    if (event.key === 'Enter' && (event.ctrlKey || event.metaKey || event.shiftKey)) {
      event.preventDefault();
      const target = event.currentTarget;
      const selectionStart = target.selectionStart;
      const selectionEnd = target.selectionEnd;
      const nextDraft = `${target.value.slice(0, selectionStart)}\n${target.value.slice(selectionEnd)}`;
      const nextCursor = selectionStart + 1;
      historyBrowsingRef.current = false;
      pendingSelectionRef.current = nextCursor;
      setDraft(nextDraft);
      setCursorPos(nextCursor);
      return;
    }
    if (event.key === 'Enter' && !event.ctrlKey && !event.metaKey && !event.shiftKey) {
      event.preventDefault();
      if (isStreaming) return;
      void dispatchSubmit(draft);
      return;
    }
    if (
      event.key === 'ArrowUp' &&
      (isBrowsingComposerHistory ||
        historyBrowsingRef.current ||
        composerHistory.includes(event.currentTarget.value) ||
        (event.currentTarget.selectionStart === 0 &&
          event.currentTarget.selectionEnd === 0 &&
          !event.currentTarget.value.includes('\n')))
    ) {
      event.preventDefault();
      historyBrowsingRef.current = true;
      recallPreviousComposerHistory();
      return;
    }
    if (
      event.key === 'ArrowDown' &&
      (isBrowsingComposerHistory ||
        historyBrowsingRef.current ||
        composerHistory.includes(event.currentTarget.value) ||
        (event.currentTarget.selectionStart === event.currentTarget.value.length &&
          event.currentTarget.selectionEnd === event.currentTarget.value.length &&
          !event.currentTarget.value.includes('\n')))
    ) {
      event.preventDefault();
      if (
        composerHistory.length > 0 &&
        event.currentTarget.value === composerHistory[composerHistory.length - 1]
      ) {
        historyBrowsingRef.current = false;
      }
      recallNextComposerHistory();
    }
  }

  const resolvedPlaceholder =
    placeholder ??
    (variant === 'home' ? t('composerPlaceholderHome') : t('composerPlaceholderFollowUp'));

  return (
    <form className={cn('w-full', className)} onSubmit={handleSubmit}>
      {/* Conditional >75% Context Compaction Bar */}
      {showCompactionBar ? (
        <div
          data-testid="context-compaction-bar"
          role="status"
          className="mb-2 flex items-center justify-between gap-3 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-1.5 text-[12px] text-foreground"
        >
          <div className="flex min-w-0 items-center gap-2">
            <Minimize2
              className="h-3.5 w-3.5 shrink-0 text-amber-700 dark:text-amber-300"
              aria-hidden="true"
            />
            <span className="truncate font-medium">
              {t('compactionBarMessage', { percent: contextPercent })}
            </span>
          </div>
          <button
            type="button"
            data-testid="compact-context-button"
            disabled={isStreaming || isCompactingContext}
            onClick={() => void compactCurrentSession()}
            className="inline-flex shrink-0 cursor-pointer items-center gap-1 rounded-md border border-amber-500/40 bg-card px-2.5 py-1 text-[11.5px] font-medium text-foreground transition hover:bg-amber-500/15 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {isCompactingContext ? (
              <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
            ) : null}
            <span>
              {isCompactingContext ? t('compactionActionBusy') : t('compactionAction')}
            </span>
          </button>
        </div>
      ) : null}

      {/* Quick Start chip for empty thread sessions */}
      {variant === 'thread' && !hasMessages && !isStreaming ? (
        <div className="mb-2 flex flex-wrap items-center gap-2 text-[12px]">
          <span className="flex shrink-0 select-none items-center gap-1 text-[11px] font-medium text-muted-foreground">
            <Sparkles className="h-3 w-3 text-primary-text" aria-hidden="true" />
            <span>{t('inputQuickStart')}</span>
          </span>
          <button
            type="button"
            onClick={() => handleActionChipClick(t('inputCheckPrompt'))}
            className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-border/25 bg-card px-2.5 py-1 text-[11.5px] font-medium text-foreground transition hover:border-border hover:bg-accent active:scale-95"
          >
            <FileSearch className="h-3.5 w-3.5 text-muted-foreground" aria-hidden="true" />
            <span>{t('inputCheckAction')}</span>
          </button>
        </div>
      ) : null}

      <div
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
        className={cn(
          'oa-box relative rounded-xl transition-shadow focus-within:shadow-[0_0_0_1px_hsl(var(--border))]',
          variant === 'home' && 'shadow-[0_2px_10px_rgba(0,0,0,0.03)]',
          isDraggingOver && 'ring-2 ring-primary',
        )}
      >
        {/* Drag overlay hint */}
        {isDraggingOver ? (
          <div className="pointer-events-none absolute inset-1 z-40 flex flex-col items-center justify-center rounded-lg border-2 border-dashed border-border bg-card/90 text-center backdrop-blur-xs">
            <Upload className="h-5 w-5 text-primary-text" aria-hidden="true" />
            <span className="mt-1 text-[12.5px] font-medium text-foreground">
              {t('composerDragOverlayTitle')}
            </span>
          </div>
        ) : null}

        {/* @ File / Artifact Fuzzy Mention Popover */}
        {mentionTrigger ? (
          <div
            data-testid="mention-popover"
            role="listbox"
            aria-label={t('mentionPopoverTitle')}
            className={cn(
              'oa-box absolute left-0 right-0 z-40 overflow-hidden rounded-xl bg-popover shadow-xl',
              popoverVert,
            )}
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
                <div className="px-3 py-3 text-center text-[12px] text-muted-foreground">
                  {t('mentionEmptySession')}
                </div>
              ) : filteredMentions.length === 0 ? (
                <div className="px-3 py-3 text-center text-[12px] text-muted-foreground">
                  {t('mentionNoMatch')}
                </div>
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
                      data-testid="mention-option"
                      onMouseEnter={() => setActiveIndex(idx)}
                      onMouseDown={(event) => {
                        event.preventDefault();
                        handleSelectMention(item);
                      }}
                      className={cn(
                        'flex w-full cursor-pointer items-center justify-between gap-2 px-3 py-1.5 text-left text-[12.5px] transition',
                        isActive
                          ? 'bg-accent text-accent-foreground'
                          : 'text-foreground hover:bg-sidebar-accent',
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
                          <div className="truncate font-mono text-[12px] font-medium">
                            {item.name}
                          </div>
                          {item.path !== item.name ? (
                            <div className="truncate font-mono text-[10.5px] text-muted-foreground">
                              {item.path}
                            </div>
                          ) : null}
                        </div>
                      </div>
                      <span
                        className={cn(
                          'shrink-0 rounded-full px-2 py-0.5 text-[10px] font-medium',
                          item.group === 'input'
                            ? 'bg-muted text-muted-foreground'
                            : 'bg-primary/35 text-foreground',
                        )}
                      >
                        {item.group === 'input'
                          ? t('mentionInputGroup')
                          : t('mentionArtifactGroup')}
                      </span>
                    </button>
                  );
                })
              )}
            </div>
          </div>
        ) : null}

        {/* / Template Command Popover */}
        {isSlashOpen ? (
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
                  <span>
                    {isCreatingTemplate ? t('slashCancelCreate') : t('slashNewTemplate')}
                  </span>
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
                    disabled={
                      isSavingTemplate ||
                      !newTemplateTitle.trim() ||
                      !newTemplatePrompt.trim()
                    }
                    onClick={() => void handleSaveNewTemplate()}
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
                        handleSelectTemplate(template);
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
                            void deleteCustomTemplate(template.id);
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
        ) : null}

        <input
          ref={fileInputRef}
          type="file"
          multiple
          hidden
          onChange={handleAttachmentChange}
          aria-label={t('uploadMessageAttachmentsAria')}
        />

        {/* Selected skills chips */}
        {selectedSkills.length > 0 ? (
          <div
            data-testid="selected-skills-bar"
            className="flex flex-wrap items-center gap-1.5 px-3.5 pt-2.5 text-[11.5px]"
          >
            <span className="select-none font-medium text-muted-foreground">
              {t('composerSelectedSkillsLabel')}
            </span>
            {selectedSkills.map((skillId) => {
              const found = availableSkills.find((item) => item.id === skillId);
              const label = found?.name ?? skillId.replace(/^custom:/, '');
              return (
                <span
                  key={skillId}
                  className="inline-flex max-w-[220px] items-center gap-1 rounded-full border border-emerald-500/35 bg-emerald-500/10 py-0.5 pl-2 pr-1 text-[11px] font-medium text-emerald-900 dark:text-emerald-200"
                >
                  <Sparkles className="h-3 w-3 shrink-0" aria-hidden="true" />
                  <span className="truncate">{label}</span>
                  <button
                    type="button"
                    aria-label={t('close')}
                    onClick={() => toggleSelectedSkill(skillId)}
                    className="cursor-pointer rounded-full p-0.5 opacity-70 transition hover:bg-background/60 hover:opacity-100"
                  >
                    <X className="h-3 w-3" aria-hidden="true" />
                  </button>
                </span>
              );
            })}
          </div>
        ) : null}

        {/* Artifact & task anchor chips */}
        {artifactAnchors.length > 0 ? (
          <div
            data-testid="artifact-anchors-bar"
            className="flex flex-wrap items-center gap-1.5 px-3.5 pt-2.5 text-[11.5px]"
          >
            <span className="select-none font-medium text-muted-foreground">
              {t('artifactAnchorsLabel')}
            </span>
            {artifactAnchors.map((anchor) => (
              <span
                key={anchor.path}
                data-testid="artifact-anchor-chip"
                title={anchor.path}
                className={cn(
                  'inline-flex max-w-[260px] items-center gap-1 rounded-full border py-0.5 pl-2 pr-1 text-[11px] font-medium',
                  anchor.kind === 'task'
                    ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-900 dark:text-emerald-200'
                    : 'border-border/25 bg-accent text-accent-foreground',
                )}
              >
                <FileText className="h-3 w-3 shrink-0" aria-hidden="true" />
                <span className="truncate font-mono">{anchor.name}</span>
                <button
                  type="button"
                  data-testid="remove-artifact-anchor"
                  aria-label={t('removeArtifactAnchorAria', { name: anchor.name })}
                  title={t('removeArtifactAnchorAria', { name: anchor.name })}
                  onClick={() => removeArtifactAnchor(anchor.path)}
                  className="cursor-pointer rounded-full p-0.5 opacity-70 transition hover:bg-background/60 hover:opacity-100"
                >
                  <X className="h-3 w-3" aria-hidden="true" />
                </button>
              </span>
            ))}
            {artifactAnchors.length > 1 ? (
              <button
                type="button"
                data-testid="clear-artifact-anchors"
                onClick={clearArtifactAnchors}
                className="cursor-pointer text-[11px] text-muted-foreground underline-offset-2 hover:text-foreground hover:underline"
              >
                {t('clearArtifactAnchors')}
              </button>
            ) : null}
          </div>
        ) : null}

        {/* Isolated pending message file chips */}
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
                  onClick={() => removePendingMessageFile(attachment)}
                  className="cursor-pointer rounded p-0.5 text-muted-foreground transition hover:bg-sidebar-accent hover:text-foreground"
                >
                  <X className="h-3 w-3" aria-hidden="true" />
                </button>
              </span>
            ))}
          </div>
        ) : null}

        {/* Textarea */}
        <textarea
          id="message-input"
          ref={textareaRef}
          autoFocus={autoFocus}
          aria-label={t('inputAria')}
          value={draft}
          onChange={(event) => {
            historyBrowsingRef.current = false;
            const nextValue = event.target.value;
            setDismissedPopoverDraft(null);
            setDraft(nextValue);
            setCursorPos(event.target.selectionStart ?? nextValue.length);
          }}
          onClick={(event) => {
            setCursorPos(event.currentTarget.selectionStart ?? draft.length);
          }}
          onKeyUp={(event) => {
            if (
              event.key !== 'ArrowUp' &&
              event.key !== 'ArrowDown' &&
              event.key !== 'Enter' &&
              event.key !== 'Escape'
            ) {
              setCursorPos(event.currentTarget.selectionStart ?? draft.length);
            }
          }}
          onKeyDown={handleComposerKeyDown}
          placeholder={resolvedPlaceholder}
          rows={variant === 'home' ? 4 : 2}
          className={cn(
            'w-full resize-none border-0 bg-transparent px-4 font-sans text-[14.5px] leading-relaxed text-foreground outline-none placeholder:text-muted-foreground/75 focus:outline-none focus:ring-0',
            variant === 'home' ? 'min-h-[96px] pb-2 pt-3.5' : 'min-h-[48px] pb-1.5 pt-3',
          )}
        />

        {/* Bottom toolbar */}
        <div className="flex items-center justify-between gap-2 px-3 pb-2.5 pt-1">
          <div className="flex items-center gap-1.5">
            {/* + Add Menu */}
            <div ref={addMenuRef} className="relative">
              <button
                type="button"
                aria-label={t('composerAddMenuAria')}
                aria-expanded={addMenuOpen}
                onClick={() => {
                  setAddMenuOpen((prev) => !prev);
                  setRunMenuOpen(false);
                }}
                className="flex h-8 w-8 items-center justify-center rounded-lg text-foreground/80 transition-colors hover:bg-sidebar-accent hover:text-foreground"
              >
                <Plus className="h-[18px] w-[18px]" strokeWidth={1.7} aria-hidden="true" />
              </button>
              {addMenuOpen ? (
                <div
                  role="menu"
                  className={cn(
                    'oa-box absolute left-0 z-40 w-60 rounded-xl bg-popover py-1.5 text-[13px] text-popover-foreground shadow-xl',
                    popoverVert,
                  )}
                >
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setAddMenuOpen(false);
                      fileInputRef.current?.click();
                    }}
                    className="flex w-full items-center gap-2.5 px-3 py-2 text-left transition-colors hover:bg-sidebar-accent"
                  >
                    <Upload className="h-4 w-4 text-muted-foreground" aria-hidden="true" />
                    <span>{t('composerAttachBtn')}</span>
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setAddMenuOpen(false);
                      const next = draft && !draft.endsWith(' ') ? `${draft} @` : `${draft}@`;
                      setDismissedPopoverDraft(null);
                      setDraft(next);
                      setCursorPos(next.length);
                      window.requestAnimationFrame(() => textareaRef.current?.focus());
                    }}
                    className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left transition-colors hover:bg-sidebar-accent"
                  >
                    <span className="flex items-center gap-2.5">
                      <FileText className="h-4 w-4 text-muted-foreground" aria-hidden="true" />
                      <span>{t('composerPickSessionFile')}</span>
                    </span>
                    <span className="font-mono text-[11px] text-muted-foreground">@</span>
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    data-testid="composer-molecule-studio-menuitem"
                    onClick={() => {
                      setAddMenuOpen(false);
                      setMoleculeStudioOpen(true);
                    }}
                    className="flex w-full items-center gap-2.5 px-3 py-2 text-left transition-colors hover:bg-sidebar-accent"
                  >
                    <FlaskConical className="h-4 w-4 text-primary-text" aria-hidden="true" />
                    <span>{t('composerMoleculeStudioBtn')}</span>
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setAddMenuOpen(false);
                      setPackagesModalOpen(true);
                    }}
                    className="flex w-full items-center gap-2.5 px-3 py-2 text-left transition-colors hover:bg-sidebar-accent"
                  >
                    <Package className="h-4 w-4 text-muted-foreground" aria-hidden="true" />
                    <span>{t('composerManagePackages')}</span>
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setSkillPickerOpen((prev) => {
                        const next = !prev;
                        if (next) void loadEnabledSkills();
                        return next;
                      });
                    }}
                    className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left transition-colors hover:bg-sidebar-accent"
                  >
                    <span className="flex items-center gap-2.5">
                      <Sparkles className="h-4 w-4 text-muted-foreground" aria-hidden="true" />
                      <span>{t('composerPickSkill')}</span>
                    </span>
                    <span className="font-mono text-[11px] text-muted-foreground">
                      {selectedSkills.length > 0 ? selectedSkills.length : '+'}
                    </span>
                  </button>
                  {skillPickerOpen ? (
                    <div className="max-h-44 overflow-y-auto border-y border-border/15 bg-sidebar/40 py-1">
                      {loadingSkills ? (
                        <div className="px-3 py-2 text-[11.5px] text-muted-foreground">{t('commonLoading')}</div>
                      ) : availableSkills.length === 0 ? (
                        <div className="px-3 py-2 text-[11.5px] text-muted-foreground">{t('composerNoEnabledSkills')}</div>
                      ) : (
                        availableSkills.map((skill) => {
                          const picked = selectedSkills.includes(skill.id);
                          return (
                            <button
                              key={skill.id}
                              type="button"
                              onClick={() => toggleSelectedSkill(skill.id)}
                              className="flex w-full items-center justify-between gap-2 px-3 py-1.5 text-left text-[12px] hover:bg-sidebar-accent"
                            >
                              <span className="truncate">{skill.name}</span>
                              {picked ? <Check className="h-3.5 w-3.5 shrink-0 text-emerald-600" /> : null}
                            </button>
                          );
                        })
                      )}
                    </div>
                  ) : null}
                  <div className="my-1 border-t border-border/15" />
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setAddMenuOpen(false);
                      navigate('/app/skills');
                    }}
                    className="flex w-full items-center gap-2.5 px-3 py-2 text-left transition-colors hover:bg-sidebar-accent"
                  >
                    <Zap className="h-4 w-4 text-muted-foreground" aria-hidden="true" />
                    <span>{t('composerBrowseSkills')}</span>
                  </button>
                </div>
              ) : null}
            </div>

            {/* Run Options Popover */}
            <div ref={runMenuRef} className="relative">
              <button
                type="button"
                aria-label={t('composerRunOptionsAria')}
                aria-expanded={runMenuOpen}
                onClick={() => {
                  setRunMenuOpen((prev) => !prev);
                  setAddMenuOpen(false);
                }}
                className={cn(
                  'flex h-8 w-8 items-center justify-center rounded-lg transition-colors hover:bg-sidebar-accent',
                  executionMode === 'plan'
                    ? 'bg-accent text-foreground'
                    : 'text-foreground/80 hover:text-foreground',
                )}
              >
                <SlidersHorizontal className="h-[16px] w-[16px]" strokeWidth={1.7} aria-hidden="true" />
              </button>
              {runMenuOpen ? (
                <div
                  className={cn(
                    'oa-box absolute left-0 z-40 w-72 space-y-1.5 rounded-xl bg-popover p-2 text-[12.5px] text-popover-foreground shadow-xl',
                    popoverVert,
                  )}
                >
                  <button
                    type="button"
                    onClick={() => {
                      setExecutionMode('run');
                      setRunMenuOpen(false);
                    }}
                    className={cn(
                      'flex w-full items-start justify-between gap-2 rounded-lg p-2 text-left transition-colors hover:bg-sidebar-accent',
                      executionMode === 'run' && 'bg-accent/70',
                    )}
                  >
                    <div>
                      <div className="flex items-center gap-1.5 font-medium text-foreground">
                        <Play className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>{t('executionModeRun')}</span>
                      </div>
                      <p className="mt-0.5 text-[11.5px] leading-snug text-muted-foreground">
                        {t('composerRunModeDesc')}
                      </p>
                    </div>
                    {executionMode === 'run' ? (
                      <Check className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                    ) : null}
                  </button>

                  <button
                    type="button"
                    onClick={() => {
                      setExecutionMode('plan');
                      setRunMenuOpen(false);
                    }}
                    className={cn(
                      'flex w-full items-start justify-between gap-2 rounded-lg p-2 text-left transition-colors hover:bg-sidebar-accent',
                      executionMode === 'plan' && 'bg-accent/70',
                    )}
                  >
                    <div>
                      <div className="flex items-center gap-1.5 font-medium text-foreground">
                        <Compass className="h-3.5 w-3.5 text-primary-text" aria-hidden="true" />
                        <span>{t('executionModePlan')}</span>
                      </div>
                      <p className="mt-0.5 text-[11.5px] leading-snug text-muted-foreground">
                        {t('composerPlanModeDesc')}
                      </p>
                    </div>
                    {executionMode === 'plan' ? (
                      <Check className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                    ) : null}
                  </button>
                </div>
              ) : null}
            </div>

            {/* Inline Auto / Plan mode toggle pill */}
            <div
              role="group"
              aria-label={t('executionModeGroupAria')}
              data-testid="execution-mode-toggle"
              data-streaming={isStreaming ? 'true' : 'false'}
              className={cn(
                'hidden items-center rounded-full border border-border/20 bg-muted p-0.5 text-[11.5px] transition-opacity sm:inline-flex',
                isStreaming && 'opacity-50 hover:opacity-90',
              )}
            >
              <button
                type="button"
                data-testid="execution-mode-run"
                aria-pressed={executionMode === 'run'}
                title={t('executionModeRunTooltip')}
                onClick={() => setExecutionMode('run')}
                className={cn(
                  'inline-flex cursor-pointer items-center gap-1 rounded-full px-2 py-0.5 font-medium transition',
                  executionMode === 'run'
                    ? 'bg-card text-foreground shadow-2xs ring-1 ring-border/20'
                    : 'text-muted-foreground hover:text-foreground',
                )}
              >
                <Play className="h-3 w-3" aria-hidden="true" />
                <span>{t('composerModeRun')}</span>
              </button>
              <button
                type="button"
                data-testid="execution-mode-plan"
                aria-pressed={executionMode === 'plan'}
                title={t('executionModePlanTooltip')}
                onClick={() => setExecutionMode('plan')}
                className={cn(
                  'inline-flex cursor-pointer items-center gap-1 rounded-full px-2 py-0.5 font-medium transition',
                  executionMode === 'plan'
                    ? 'bg-primary text-primary-foreground shadow-2xs ring-1 ring-border/30'
                    : 'text-muted-foreground hover:text-foreground',
                )}
              >
                <Compass className="h-3 w-3" aria-hidden="true" />
                <span>{t('composerModePlan')}</span>
              </button>
            </div>
          </div>

          <div className="flex items-center gap-2">
            {/* Quick RDKit Molecule Studio button */}
            <button
              type="button"
              data-testid="composer-molecule-studio-btn"
              title={t('composerMoleculeStudioBtn')}
              aria-label={t('composerMoleculeStudioBtn')}
              onClick={() => setMoleculeStudioOpen(true)}
              className="hidden h-7 w-7 items-center justify-center rounded-full border border-border/20 bg-muted text-muted-foreground transition hover:border-border/45 hover:text-foreground sm:inline-flex cursor-pointer"
            >
              <FlaskConical className="h-3.5 w-3.5" />
            </button>

            {/* Server-Allowlisted Model Profile Switcher */}
            {modelProfiles.length > 0 ? (
              <select
                data-testid="composer-model-profile-select"
                aria-label={t('composerModelProfileAria')}
                value={
                  selectedModelProfileId ||
                  modelProfiles.find((p) => p.default)?.id ||
                  modelProfiles[0].id
                }
                onChange={(e) => {
                  const chosen = e.target.value;
                  const defId = modelProfiles.find((p) => p.default)?.id ?? modelProfiles[0].id;
                  setSelectedModelProfileId(chosen === defId ? null : chosen);
                }}
                className="hidden h-7 max-w-[165px] truncate rounded-full border border-border/25 bg-muted px-2.5 font-mono text-[11px] font-medium text-foreground outline-none transition hover:border-border/50 sm:inline-block cursor-pointer"
              >
                {modelProfiles.map((profile) => (
                  <option key={profile.id} value={profile.id}>
                    {profile.label} · {profile.model}
                  </option>
                ))}
              </select>
            ) : null}

            {/* Context utilization + /compact pill */}
            {contextRatio !== null && contextWindowTokens ? (
              <button
                type="button"
                disabled={isStreaming || isCompactingContext}
                onClick={() => void compactCurrentSession()}
                title={t('composerContextPillTooltip', {
                  percent: contextPercent,
                  used: formatCompactCount(contextTokens ?? 0),
                  limit: formatCompactCount(contextWindowTokens),
                })}
                className={cn(
                  'inline-flex h-7 items-center gap-1 rounded-full border px-2 font-mono text-[10.5px] font-medium transition disabled:cursor-not-allowed disabled:opacity-60',
                  contextPercent > 75
                    ? 'border-amber-500/40 bg-amber-500/10 text-amber-900 dark:text-amber-200 hover:bg-amber-500/20'
                    : 'border-border/20 bg-muted text-muted-foreground hover:border-border/40 hover:text-foreground',
                )}
              >
                {isCompactingContext ? (
                  <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
                ) : (
                  <Minimize2 className="h-3 w-3" aria-hidden="true" />
                )}
                <span>{t('composerContextPill', { percent: contextPercent })}</span>
              </button>
            ) : null}

            {isStopping ? (
              <span
                data-testid="composer-stopping-notice"
                className="hidden text-[11px] font-medium text-amber-700 dark:text-amber-300 sm:inline"
              >
                {t('stoppingStatusNotice')}
              </span>
            ) : null}

            {/* Send / Stop Button */}
            <button
              id="send-button"
              type={isStreaming ? 'button' : 'submit'}
              aria-label={isStreaming ? t('cancelCurrentRunAria') : t('send')}
              disabled={isStreaming ? isStopping : !draft.trim()}
              onClick={isStreaming ? () => void stopStreaming() : undefined}
              className={cn(
                'flex h-9 w-9 shrink-0 items-center justify-center rounded-full border border-border transition-all',
                isStreaming
                  ? 'bg-destructive text-destructive-foreground hover:brightness-95 disabled:cursor-wait disabled:opacity-75'
                  : draft.trim()
                    ? 'bg-primary text-primary-foreground hover:brightness-95'
                    : 'cursor-default bg-primary/55 text-primary-foreground/65',
              )}
            >
              {isStreaming ? (
                <Square className="h-3.5 w-3.5 fill-current" aria-hidden="true" />
              ) : (
                <Send className="h-4 w-4" strokeWidth={1.8} aria-hidden="true" />
              )}
            </button>
          </div>
        </div>
      </div>
    </form>
  );
}
