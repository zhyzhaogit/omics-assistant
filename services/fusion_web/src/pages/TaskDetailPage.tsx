import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  ArrowDown,
  Ban,
  Check,
  Copy,
  Download,
  GitFork,
  Loader2,
  Package,
  PanelRight,
  Pencil,
  RotateCcw,
  Share2,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  ThumbsDown,
  ThumbsUp,
  Upload,
  X,
} from 'lucide-react';
import { useOmicsStore, type ChatMessage, type TraceEvent } from '../store/useOmicsStore';
import {
  getEffectiveContextTokens,
  getRunLifecycleStatus,
  selectLatestRun,
} from '../store/storeHelpers';
import { useUiStore } from '../store/uiStore';
import { fusionClient, type ApiFollowUpSuggestion, type ApiMessageFeedback } from '../api/fusionClient';
import { computeDurationMs, formatDurationMs } from '../store/reducers/traceReducer';
import { PromptComposer } from '../components/composer/PromptComposer';
import { PlanApprovalCard } from '../components/approval/PlanApprovalCard';
import { GovernanceCaveatBanner } from '../components/governance/GovernanceCaveatBanner';
import { AnalysisOverviewCard } from '../components/artifacts/AnalysisOverviewCard';
import { classifyArtifactTier } from '../components/artifacts/ArtifactPreviewContent';
import { MarkdownRenderer } from '../components/markdown/MarkdownRenderer';
import {
  TraceAccordion,
  compactTraceInvocations,
  formatTraceDisplayTitle,
  matchesTraceFocus,
  type TraceAccordionRecord,
} from '../components/workspace/TraceAccordion';
import { DockedFileViewer } from '../components/workspace/DockedFileViewer';
import { TaskInspector } from '../components/workspace/TaskInspector';
import { downloadContent } from '../lib/download';
import { useEscapeKey } from '../lib/useEscapeKey';
import { cn } from '../lib/utils';
import { summarizeTaskTitle } from '../utils/taskTitler';
import { useI18n } from '../i18n';

type TurnNode =
  | { kind: 'message'; id: string; message: ChatMessage; createdAt?: string }
  | { kind: 'trace'; id: string; trace: TraceAccordionRecord; createdAt?: string }
  | { kind: 'trace-group'; id: string; traces: TraceAccordionRecord[]; createdAt?: string };

interface ConversationTurn {
  id: string;
  user: ChatMessage | null;
  assistants: ChatMessage[];
  traces: TraceAccordionRecord[];
  groupedNodes: TurnNode[];
}

function parseTimestamp(value?: string): number | null {
  if (!value) return null;
  const parsed = Date.parse(value);
  return Number.isNaN(parsed) ? null : parsed;
}

function formatCompactTokens(tokens: number): string {
  if (!Number.isFinite(tokens) || tokens <= 0) return '0';
  if (tokens < 1000) return String(Math.round(tokens));
  if (tokens < 1_000_000) return `${(tokens / 1000).toFixed(1)}k`;
  return `${(tokens / 1_000_000).toFixed(2)}M`;
}

function hasCompletedAssistant(turn: ConversationTurn): boolean {
  return turn.assistants.some((m) => !m.isPending && m.content.trim().length > 0);
}

function buildTurns(
  messages: ChatMessage[],
  compactedTraces: TraceAccordionRecord[],
  runStatusById: Map<string, string>,
): ConversationTurn[] {
  const turns: ConversationTurn[] = [];
  let current: ConversationTurn | null = null;

  for (const message of messages) {
    if (message.role === 'user') {
      current = {
        id: `turn-${message.id}`,
        user: message,
        assistants: [],
        traces: [],
        groupedNodes: [],
      };
      turns.push(current);
      continue;
    }
    if (!current) {
      current = {
        id: `turn-orphan-${message.id}`,
        user: null,
        assistants: [],
        traces: [],
        groupedNodes: [],
      };
      turns.push(current);
    }
    current.assistants.push(message);
  }

  if (turns.length === 0) return [];

  for (const trace of compactedTraces) {
    const traceTime = parseTimestamp(trace.createdAt);
    if (traceTime === null) {
      turns[turns.length - 1].traces.push(trace);
      continue;
    }
    const targetIdx = turns.findIndex((turn, index) => {
      const start = parseTimestamp(turn.user?.createdAt) ?? Number.NEGATIVE_INFINITY;
      const nextStart = parseTimestamp(turns[index + 1]?.user?.createdAt) ?? Number.POSITIVE_INFINITY;
      return traceTime >= start && traceTime < nextStart;
    });
    turns[targetIdx >= 0 ? targetIdx : turns.length - 1].traces.push(trace);
  }

  for (const turn of turns) {
    const turnDone = hasCompletedAssistant(turn);
    turn.traces = turn.traces.map((tr) => {
      if (tr.status !== 'in_progress') return tr;
      const runStatus = tr.runId ? runStatusById.get(tr.runId) : undefined;
      const settled =
        runStatus === 'completed' || (turnDone && !runStatus)
          ? 'completed'
          : runStatus === 'failed'
            ? 'failed'
            : undefined;
      if (!settled) return tr;
      return {
        ...tr,
        status: settled,
        duration: formatDurationMs(tr.durationMs, { running: false }),
      };
    });

    const items: Array<
      | { kind: 'message'; id: string; message: ChatMessage; createdAt?: string }
      | { kind: 'trace'; id: string; trace: TraceAccordionRecord; createdAt?: string }
    > = [
      ...turn.traces.map((trace) => ({
        kind: 'trace' as const,
        id: trace.id,
        trace,
        createdAt: trace.createdAt,
      })),
      ...turn.assistants.map((message) => ({
        kind: 'message' as const,
        id: `msg-${message.id}`,
        message,
        createdAt: message.createdAt,
      })),
    ];

    items.sort((a, b) => {
      const tA = parseTimestamp(a.createdAt) ?? Number.MIN_SAFE_INTEGER;
      const tB = parseTimestamp(b.createdAt) ?? Number.MIN_SAFE_INTEGER;
      if (tA !== tB) return tA - tB;
      if (a.kind !== b.kind) return a.kind === 'message' ? -1 : 1;
      return a.id.localeCompare(b.id);
    });

    const grouped: TurnNode[] = [];
    let pending: TraceAccordionRecord[] = [];
    let groupIdx = 0;

    const flush = () => {
      if (pending.length === 0) return;
      grouped.push({
        kind: 'trace-group',
        id: `${turn.id}-tg-${groupIdx++}`,
        traces: pending,
        createdAt: pending[0].createdAt,
      });
      pending = [];
    };

    for (const item of items) {
      if (item.kind === 'trace') {
        pending.push(item.trace);
      } else {
        flush();
        grouped.push(item);
      }
    }
    flush();

    turn.groupedNodes = grouped;
  }

  return turns;
}

export function TaskDetailPage() {
  const { projectId, taskId } = useParams<{ projectId?: string; taskId?: string }>();
  const navigate = useNavigate();
  const { t, locale } = useI18n();

  const projects = useOmicsStore((state) => state.projects);
  const sessions = useOmicsStore((state) => state.sessions);
  const activeSessionId = useOmicsStore((state) => state.activeSessionId);
  const activeProjectId = useOmicsStore((state) => state.activeProjectId);
  const messages = useOmicsStore((state) => state.messages);
  const traces = useOmicsStore((state) => state.traces);
  const runs = useOmicsStore((state) => state.runs);
  const planSteps = useOmicsStore((state) => state.planSteps);
  const artifacts = useOmicsStore((state) => state.artifacts);
  const capabilities = useOmicsStore((state) => state.capabilities);
  const telemetry = useOmicsStore((state) => state.telemetry);
  const planApproval = useOmicsStore((state) => state.planApproval);
  const latestStopProof = useOmicsStore((state) => state.latestStopProof);
  const governance = useOmicsStore((state) => state.governance);
  const focusedStepId = useOmicsStore((state) => state.focusedStepId);
  const isLoading = useOmicsStore((state) => state.isLoading);
  const isStreaming = useOmicsStore((state) => state.isStreaming);
  const activeRunId = useOmicsStore((state) => state.activeRunId);
  const errorMessage = useOmicsStore((state) => state.errorMessage);
  const isCompactingContext = useOmicsStore((state) => state.isCompactingContext);

  const switchSession = useOmicsStore((state) => state.switchSession);
  const renameSession = useOmicsStore((state) => state.renameSession);
  const uploadCloudFiles = useOmicsStore((state) => state.uploadCloudFiles);
  const retryMessage = useOmicsStore((state) => state.retryMessage);
  const prefillComposer = useOmicsStore((state) => state.prefillComposer);
  const clearErrorMessage = useOmicsStore((state) => state.clearErrorMessage);
  const compactCurrentSession = useOmicsStore((state) => state.compactCurrentSession);
  const loadScientificReport = useOmicsStore((state) => state.loadScientificReport);
  const setFocusedStepId = useOmicsStore((state) => state.setFocusedStepId);

  const layoutConfig = useUiStore((state) => state.layoutConfig);
  const toggleLayoutPanel = useUiStore((state) => state.toggleLayoutPanel);
  const dockedTabs = useUiStore((state) => state.dockedTabs);
  const activeDockedTabId = useUiStore((state) => state.activeDockedTabId);
  const openDockedTab = useUiStore((state) => state.openDockedTab);
  const clearDockedTabs = useUiStore((state) => state.clearDockedTabs);
  const setSidebarCollapsed = useUiStore((state) => state.setSidebarCollapsed);
  const setShareSessionId = useUiStore((state) => state.setShareSessionId);
  const setPackagesModalOpen = useUiStore((state) => state.setPackagesModalOpen);
  const isMobileWorkspaceOpen = useUiStore((state) => state.isMobileWorkspaceOpen);
  const setMobileWorkspaceOpen = useUiStore((state) => state.setMobileWorkspaceOpen);
  const pushToast = useUiStore((state) => state.pushToast);

  const [editingTitle, setEditingTitle] = useState(false);
  const [feedbackMap, setFeedbackMap] = useState<Record<number, ApiMessageFeedback>>({});
  const [feedbackDraftIdx, setFeedbackDraftIdx] = useState<number | null>(null);
  const [feedbackComment, setFeedbackComment] = useState('');
  const [followUps, setFollowUps] = useState<ApiFollowUpSuggestion[]>([]);
  const [parentSessionId, setParentSessionId] = useState<string | null>(null);
  const [forkedFromMessageIndex, setForkedFromMessageIndex] = useState<number | null>(null);
  const [forkingIdx, setForkingIdx] = useState<number | null>(null);
  const [duplicating, setDuplicating] = useState(false);
  const prevSessionRef = useRef<string | null>(null);

  const persistedMessageIndexById = useMemo(() => {
    const map = new Map<string, number>();
    let idx = 0;
    for (const msg of messages) {
      if (msg.isPending && !msg.content.trim()) continue;
      if (msg.id.startsWith('namespace-reset-')) continue;
      if (msg.role === 'user' || msg.role === 'assistant') {
        map.set(msg.id, idx);
        idx += 1;
      }
    }
    return map;
  }, [messages]);

  useEffect(() => {
    if (prevSessionRef.current !== activeSessionId) {
      prevSessionRef.current = activeSessionId;
      setFeedbackMap({});
      setFeedbackDraftIdx(null);
      setFeedbackComment('');
      setFollowUps([]);
      setParentSessionId(null);
      setForkedFromMessageIndex(null);
    }

    if (!activeSessionId || isStreaming) {
      return;
    }
    let cancelled = false;
    void fusionClient
      .getProjection(activeSessionId)
      .then((proj) => {
        if (cancelled) return;
        const rawFb = proj.feedback ?? {};
        const nextFb: Record<number, ApiMessageFeedback> = {};
        for (const [key, val] of Object.entries(rawFb)) {
          const idx = Number(key);
          if (Number.isInteger(idx) && val) nextFb[idx] = val;
        }
        setFeedbackMap(nextFb);
        setParentSessionId(proj.session?.parent_session_id ?? null);
        setForkedFromMessageIndex(
          typeof proj.session?.forked_from_message_index === 'number'
            ? proj.session.forked_from_message_index
            : null,
        );
      })
      .catch(() => {});
    void fusionClient
      .getFollowUps(activeSessionId, locale === 'en' ? 'en' : 'zh')
      .then((items) => {
        if (!cancelled) setFollowUps(items);
      })
      .catch(() => {
        if (!cancelled) setFollowUps([]);
      });
    return () => {
      cancelled = true;
    };
  }, [activeSessionId, isStreaming, locale]);

  const handleForkFromMessage = async (messageIndex: number) => {
    if (!activeSessionId || isStreaming || forkingIdx !== null) return;
    setForkingIdx(messageIndex);
    try {
      const forked = await fusionClient.forkSession(activeSessionId, messageIndex);
      pushToast(t('taskForkSuccess'), 'success');
      const targetProj = forked.project_id || activeProjectId;
      useOmicsStore.setState((state) => ({
        sessions: [
          {
            id: forked.id,
            title: forked.title || forked.id,
            project_id: targetProj,
            updated_at: forked.updated_at,
            created_at: forked.created_at,
          },
          ...state.sessions.filter((item) => item.id !== forked.id),
        ],
      }));
      navigate(`/app/projects/${encodeURIComponent(targetProj)}/tasks/${encodeURIComponent(forked.id)}`);
    } catch (err) {
      pushToast(t('toastActionFailed', { message: err instanceof Error ? err.message : String(err) }), 'error');
    } finally {
      setForkingIdx(null);
    }
  };

  const handleDuplicateTask = async () => {
    if (!activeSessionId || duplicating) return;
    setDuplicating(true);
    try {
      const copy = await fusionClient.duplicateSession(activeSessionId);
      pushToast(t('taskDuplicateSuccess'), 'success');
      const targetProj = copy.project_id || activeProjectId;
      useOmicsStore.setState((state) => ({
        sessions: [
          {
            id: copy.id,
            title: copy.title || copy.id,
            project_id: targetProj,
            updated_at: copy.updated_at,
            created_at: copy.created_at,
          },
          ...state.sessions.filter((item) => item.id !== copy.id),
        ],
      }));
      navigate(`/app/projects/${encodeURIComponent(targetProj)}/tasks/${encodeURIComponent(copy.id)}`);
    } catch (err) {
      pushToast(t('toastActionFailed', { message: err instanceof Error ? err.message : String(err) }), 'error');
    } finally {
      setDuplicating(false);
    }
  };

  const handleToggleFeedback = async (messageIndex: number, rating: 'up' | 'down') => {
    if (!activeSessionId) return;
    const existing = feedbackMap[messageIndex];
    try {
      if (existing && existing.rating === rating && rating === 'up') {
        await fusionClient.deleteMessageFeedback(activeSessionId, messageIndex);
        setFeedbackMap((prev) => {
          const next = { ...prev };
          delete next[messageIndex];
          return next;
        });
        pushToast(t('feedbackCleared'), 'info');
        return;
      }
      if (rating === 'down') {
        setFeedbackDraftIdx(messageIndex);
        setFeedbackComment(existing?.comment ?? '');
        if (existing?.rating === 'down') {
          return;
        }
      }
      const saved = await fusionClient.submitMessageFeedback(activeSessionId, messageIndex, rating);
      setFeedbackMap((prev) => ({ ...prev, [messageIndex]: saved }));
      if (rating === 'up') {
        setFeedbackDraftIdx(null);
        pushToast(t('feedbackSaved'), 'success');
      }
    } catch (err) {
      pushToast(t('toastActionFailed', { message: err instanceof Error ? err.message : String(err) }), 'error');
    }
  };

  const handleSubmitFeedbackComment = async (messageIndex: number) => {
    if (!activeSessionId) return;
    try {
      const saved = await fusionClient.submitMessageFeedback(
        activeSessionId,
        messageIndex,
        'down',
        feedbackComment,
      );
      setFeedbackMap((prev) => ({ ...prev, [messageIndex]: saved }));
      setFeedbackDraftIdx(null);
      setFeedbackComment('');
      pushToast(t('feedbackSaved'), 'success');
    } catch (err) {
      pushToast(t('toastActionFailed', { message: err instanceof Error ? err.message : String(err) }), 'error');
    }
  };
  const [titleDraft, setTitleDraft] = useState('');
  const [layoutMenuOpen, setLayoutMenuOpen] = useState(false);
  const [isDraggingFiles, setIsDraggingFiles] = useState(false);
  const [copiedMessageId, setCopiedMessageId] = useState<string | null>(null);
  const [reviewingMsgId, setReviewingMsgId] = useState<string | null>(null);
  const [showScrollToBottom, setShowScrollToBottom] = useState(false);
  const [nowTick, setNowTick] = useState(() => Date.now());
  const [centerRatio, setCenterRatio] = useState(46);

  const layoutMenuRef = useRef<HTMLDivElement>(null);
  const titleInputRef = useRef<HTMLInputElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const splitContainerRef = useRef<HTMLDivElement>(null);
  const isNearBottomRef = useRef(true);
  const dragDepthRef = useRef(0);
  const lastRequestedTaskRef = useRef<string | null>(null);
  const prevTaskIdRef = useRef<string | undefined>(undefined);
  const autoCollapsedSidebarRef = useRef(false);
  const prevViewerOpenRef = useRef(false);

  useEscapeKey(isMobileWorkspaceOpen, () => setMobileWorkspaceOpen(false));

  // Clear docked tabs on session switch & sync URL taskId to store without duplicate fetches.
  useEffect(() => {
    if (!taskId) return;
    if (prevTaskIdRef.current !== undefined && prevTaskIdRef.current !== taskId) {
      const uiState = useUiStore.getState();
      if (uiState.dockedTabs.some((tab) => tab.sessionId === taskId)) {
        for (const tab of uiState.dockedTabs) {
          if (tab.sessionId !== taskId) uiState.closeDockedTab(tab.id);
        }
      } else {
        clearDockedTabs();
      }
      setEditingTitle(false);
      setShowScrollToBottom(false);
      isNearBottomRef.current = true;
    }
    prevTaskIdRef.current = taskId;

    if (activeSessionId === taskId) {
      lastRequestedTaskRef.current = taskId;
      return;
    }
    if (lastRequestedTaskRef.current === taskId) return;
    lastRequestedTaskRef.current = taskId;
    void switchSession(taskId);
  }, [taskId, activeSessionId, switchSession, clearDockedTabs]);

  // Auto-collapse ProjectSidebar when opening DockedFileViewer on viewport < 1440px (or resizing below 1440px while open), and restore on close.
  const isViewerOpen = dockedTabs.length > 0;
  useEffect(() => {
    const wasOpen = prevViewerOpenRef.current;
    prevViewerOpenRef.current = isViewerOpen;
    if (typeof window === 'undefined') return;

    const collapseIfCompact = () => {
      if (window.innerWidth < 1440 && !useUiStore.getState().sidebarCollapsed) {
        autoCollapsedSidebarRef.current = true;
        setSidebarCollapsed(true);
      }
    };

    if (isViewerOpen) {
      collapseIfCompact();
      window.addEventListener('resize', collapseIfCompact);
      return () => {
        window.removeEventListener('resize', collapseIfCompact);
      };
    }

    if (wasOpen && autoCollapsedSidebarRef.current) {
      autoCollapsedSidebarRef.current = false;
      setSidebarCollapsed(false);
    }
  }, [isViewerOpen, setSidebarCollapsed]);

  // Close layout menu on outside click.
  useEffect(() => {
    const onMouseDown = (e: MouseEvent) => {
      if (layoutMenuRef.current && !layoutMenuRef.current.contains(e.target as Node)) {
        setLayoutMenuOpen(false);
      }
    };
    document.addEventListener('mousedown', onMouseDown);
    return () => document.removeEventListener('mousedown', onMouseDown);
  }, []);

  useEffect(() => {
    if (editingTitle) {
      titleInputRef.current?.focus();
      titleInputRef.current?.select();
    }
  }, [editingTitle]);

  // Tick elapsed timer every second while streaming.
  useEffect(() => {
    if (!isStreaming) return;
    setNowTick(Date.now());
    const id = window.setInterval(() => setNowTick(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [isStreaming]);

  const resolvedProjectId = projectId || activeProjectId;
  const activeProject = projects.find((p) => p.id === resolvedProjectId) ?? null;
  const activeSession = sessions.find((s) => s.id === (taskId || activeSessionId)) ?? null;
  const firstUserContent = messages.find((m) => m.role === 'user')?.content.trim() ?? '';
  const sessionTitle =
    activeSession?.title?.trim() ||
    (firstUserContent ? summarizeTaskTitle(firstUserContent, t('untitledTask')) : t('untitledTask'));

  const deliverables = useMemo(
    () => artifacts.filter((a) => classifyArtifactTier(a) === 'deliverable'),
    [artifacts],
  );

  const runStatusById = useMemo(
    () =>
      new Map(
        runs.map((run) => {
          const raw = run.rawStatus?.trim().toLowerCase();
          const status = raw === 'cancelled' || raw === 'canceled' ? 'cancelled' : getRunLifecycleStatus(run);
          return [run.id, status] as const;
        }),
      ),
    [runs],
  );

  const compactedTraces = useMemo(() => {
    const filtered: TraceAccordionRecord[] = traces
      .filter(
        (tr: TraceEvent) =>
          tr.visibleInTimeline !== false ||
          (tr.status === 'in_progress' && tr.runId && runStatusById.get(tr.runId) === 'cancelled'),
      )
      .map((tr: TraceEvent) => {
        if (tr.status === 'in_progress' && tr.runId && runStatusById.get(tr.runId) === 'cancelled') {
          return {
            ...tr,
            status: 'pending' as const,
            terminalOutcome: 'cancelled' as const,
            visibleInTimeline: true,
          };
        }
        return tr;
      });
    return compactTraceInvocations(filtered, planSteps, {
      inputSection: t('inputSection'),
      stdoutSection: t('stdoutSection'),
      stderrSection: t('stderrSection'),
      outputSection: t('outputSection'),
      executorSection: t('executorSection'),
    });
  }, [traces, planSteps, runStatusById, t]);

  const turns = useMemo(
    () => buildTurns(messages, compactedTraces, runStatusById),
    [messages, compactedTraces, runStatusById],
  );

  const latestRun = useMemo(() => selectLatestRun(runs), [runs]);
  const activeRun = isStreaming && activeRunId ? runs.find((r) => r.id === activeRunId) : undefined;
  const currentRun = isStreaming ? activeRun : latestRun;
  const currentRunStatus = currentRun ? getRunLifecycleStatus(currentRun) : null;
  const activeStopProof =
    latestStopProof && (!currentRun || latestStopProof.runId === currentRun.id) ? latestStopProof : null;

  const runPillState: 'running' | 'awaiting_approval' | 'stopped' | 'failed' | 'idle' = (() => {
    if (currentRunStatus === 'cancelled' || activeStopProof) return 'stopped';
    if (currentRunStatus === 'failed' || (!currentRunStatus && errorMessage)) return 'failed';
    if (planApproval.status === 'pending' || currentRunStatus === 'awaiting_approval') return 'awaiting_approval';
    if (isStreaming && (!activeRun || currentRunStatus === 'running' || currentRunStatus === 'pending')) {
      return 'running';
    }
    return 'idle';
  })();

  const elapsedLabel = useMemo(() => {
    if (!currentRun?.startedAt) return null;
    const endRef = runPillState === 'running' ? new Date(nowTick).toISOString() : currentRun.endedAt ?? undefined;
    const ms = computeDurationMs(currentRun.startedAt, endRef);
    if (ms === null && runPillState !== 'running') return null;
    return formatDurationMs(ms, { running: runPillState === 'running' });
  }, [currentRun?.startedAt, currentRun?.endedAt, runPillState, nowTick]);

  const modelName = useMemo(() => {
    const configured = capabilities?.runtime?.model?.trim();
    if (configured) return configured;
    const family = capabilities?.runtime?.streaming?.model_family;
    return typeof family === 'string' && family.trim() && family !== 'unknown' ? family.trim() : '—';
  }, [capabilities]);

  const liveStepCount = useMemo(() => {
    if (runPillState === 'running') {
      const target = activeRunId ? traces.filter((tr) => tr.runId === activeRunId) : traces;
      const starts = target.filter((tr) => tr.eventType === 'tool_call_started' || tr.eventType === 'execution_started');
      if (starts.length > 0) return starts.length;
    }
    return telemetry.lastRunUsage?.generateCalls ?? telemetry.generateCalls ?? 0;
  }, [runPillState, activeRunId, traces, telemetry.lastRunUsage?.generateCalls, telemetry.generateCalls]);

  const contextWindowTokens = capabilities?.runtime?.context_window_tokens ?? null;
  const contextTokens = getEffectiveContextTokens(telemetry);
  const contextPercent =
    contextWindowTokens && contextWindowTokens > 0 && contextTokens > 0
      ? Math.min(100, Math.round((contextTokens / contextWindowTokens) * 100))
      : null;

  const handleScroll = useCallback(() => {
    const el = scrollRef.current;
    if (!el) return;
    const distance = el.scrollHeight - el.scrollTop - el.clientHeight;
    const nearBottom = distance < 96;
    isNearBottomRef.current = nearBottom;
    setShowScrollToBottom(!nearBottom && el.scrollHeight > el.clientHeight + 120);
  }, []);

  const scrollToBottom = useCallback((smooth = true) => {
    const el = scrollRef.current;
    if (!el) return;
    isNearBottomRef.current = true;
    setShowScrollToBottom(false);
    el.scrollTo({ top: el.scrollHeight, behavior: smooth ? 'smooth' : 'auto' });
  }, []);

  const latestMsgLen = messages.length > 0 ? messages[messages.length - 1]?.content.length ?? 0 : 0;
  useEffect(() => {
    if (turns.length === 0) {
      setShowScrollToBottom(false);
      return;
    }
    if (isNearBottomRef.current) {
      scrollToBottom(false);
    }
  }, [turns.length, messages.length, latestMsgLen, isStreaming, scrollToBottom]);

  const commitTitleEdit = async () => {
    setEditingTitle(false);
    const trimmed = titleDraft.trim();
    if (!activeSessionId || !trimmed || trimmed === sessionTitle) return;
    await renameSession(activeSessionId, trimmed);
    pushToast(t('taskDetailTitleUpdated'), 'success');
  };

  const handleOpenTraceTab = (trace: TraceAccordionRecord) => {
    openDockedTab({
      id: `trace:${trace.id}`,
      kind: 'trace',
      traceId: trace.id,
      title: formatTraceDisplayTitle(trace.title, t('brandName')),
    });
  };

  const handleLocateTrace = (traceIdOrStepId: string) => {
    setFocusedStepId(traceIdOrStepId);
    const matched = compactedTraces.find(
      (tr) => tr.id === traceIdOrStepId || tr.stepId === traceIdOrStepId || matchesTraceFocus(tr, traceIdOrStepId),
    );
    if (matched) {
      handleOpenTraceTab(matched);
    }
  };

  const handleReviewMessage = async (msgId: string) => {
    if (!activeSessionId || reviewingMsgId) return;
    setReviewingMsgId(msgId);
    try {
      await fusionClient.finalizeGovernance(activeSessionId);
      const report = await loadScientificReport(governance?.analysis_run_id ?? undefined);
      pushToast(t('taskDetailGovernanceFinalized'), 'success');
      openDockedTab({
        id: 'report',
        kind: 'report',
        runId: report?.run_id ?? governance?.analysis_run_id ?? undefined,
        title: t('viewerTabReport'),
      });
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      pushToast(t('taskDetailGovernanceFailed', { message }), 'error');
    } finally {
      setReviewingMsgId(null);
    }
  };

  const handleCopyText = async (id: string, text: string, successKey: 'taskDetailMessageCopied' | 'toastCopied') => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedMessageId(id);
      pushToast(t(successKey), 'success');
      window.setTimeout(() => {
        setCopiedMessageId((cur) => (cur === id ? null : cur));
      }, 1800);
    } catch {
      pushToast(t('toastCopyFailed'), 'error');
    }
  };

  const handleExportMarkdown = (content: string) => {
    const safeTitle = sessionTitle.replace(/[^\w\u4e00-\u9fa5-]+/g, '_').slice(0, 48) || 'omics_report';
    downloadContent(`${safeTitle}.md`, content, 'text/markdown;charset=utf-8');
    pushToast(t('taskDetailExportedMarkdown'), 'success');
  };

  // Drag-and-drop OS file upload overlay
  const handleDragEnter = (e: DragEvent<HTMLDivElement>) => {
    if (!e.dataTransfer.types.includes('Files')) return;
    e.preventDefault();
    dragDepthRef.current += 1;
    setIsDraggingFiles(true);
  };

  const handleDragOver = (e: DragEvent<HTMLDivElement>) => {
    if (!e.dataTransfer.types.includes('Files')) return;
    e.preventDefault();
  };

  const handleDragLeave = (e: DragEvent<HTMLDivElement>) => {
    if (!e.dataTransfer.types.includes('Files')) return;
    e.preventDefault();
    dragDepthRef.current = Math.max(0, dragDepthRef.current - 1);
    if (dragDepthRef.current === 0) setIsDraggingFiles(false);
  };

  const handleDrop = (e: DragEvent<HTMLDivElement>) => {
    if (!e.dataTransfer.files || e.dataTransfer.files.length === 0) return;
    e.preventDefault();
    dragDepthRef.current = 0;
    setIsDraggingFiles(false);
    const files = Array.from(e.dataTransfer.files);
    void uploadCloudFiles(files).then((ok) => {
      if (ok) {
        pushToast(t('toastUploaded', { count: files.length }), 'success');
      } else {
        pushToast(t('toastUploadFailed'), 'error');
      }
    });
  };

  // Resizable split between #center-pane and DockedFileViewer
  const handleCenterSplitDrag = (e: React.MouseEvent) => {
    e.preventDefault();
    const container = splitContainerRef.current;
    if (!container) return;
    const rect = container.getBoundingClientRect();
    const onMove = (ev: MouseEvent) => {
      if (rect.width <= 0) return;
      const pct = ((ev.clientX - rect.left) / rect.width) * 100;
      setCenterRatio(Math.min(68, Math.max(32, pct)));
    };
    const onUp = () => {
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  };

  const activeTraceId = activeDockedTabId?.startsWith('trace:') ? activeDockedTabId.slice(6) : null;
  const showCompactionNotice =
    !isStreaming && messages.length >= 16 && (contextPercent === null || contextPercent >= 65);

  if (taskId && !isLoading && activeSessionId !== taskId && lastRequestedTaskRef.current === taskId && errorMessage) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 bg-background p-6 text-center text-muted-foreground">
        <p className="text-[14px] text-foreground">{t('taskDetailMissingSession')}</p>
        <p className="max-w-md font-mono text-[12px]">{errorMessage}</p>
        <button
          type="button"
          onClick={() => navigate(`/app/projects/${resolvedProjectId}`)}
          className="rounded-lg border border-border bg-primary px-4 py-1.5 text-[13px] font-medium text-primary-foreground cursor-pointer"
        >
          {t('commonBack')}
        </button>
      </div>
    );
  }

  return (
    <div className="flex h-full min-h-0 min-w-0 flex-col overflow-hidden bg-background text-foreground">
      {/* 46px Top Bar */}
      <header className="oa-border-b flex h-[46px] shrink-0 items-center justify-between gap-2 bg-background px-3 sm:px-4">
        {/* Left: Project Breadcrumb + Editable Title + Share + Layout */}
        <div className="flex min-w-0 flex-1 items-center gap-2">
          <button
            type="button"
            onClick={() => navigate(`/app/projects/${resolvedProjectId}`)}
            className="shrink-0 truncate max-w-[140px] text-[13px] text-muted-foreground hover:text-foreground cursor-pointer"
          >
            {activeProject?.title ?? t('sidebarTitle')}
          </button>
          <span className="shrink-0 text-muted-foreground/60">/</span>

          {editingTitle ? (
            <div className="flex min-w-0 items-center gap-1">
              <input
                ref={titleInputRef}
                value={titleDraft}
                onChange={(e) => setTitleDraft(e.target.value)}
                onBlur={() => void commitTitleEdit()}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault();
                    void commitTitleEdit();
                  } else if (e.key === 'Escape') {
                    e.preventDefault();
                    setEditingTitle(false);
                  }
                }}
                className="h-7 min-w-[140px] max-w-[280px] rounded border border-border bg-card px-2 text-[13px] font-medium text-foreground outline-none"
              />
              <button
                type="button"
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => void commitTitleEdit()}
                className="rounded p-1 text-emerald-600 hover:bg-sidebar-accent cursor-pointer"
              >
                <Check className="h-3.5 w-3.5" />
              </button>
            </div>
          ) : (
            <button
              type="button"
              title={t('taskDetailEditTitleHint')}
              onClick={() => {
                if (!activeSessionId) return;
                setTitleDraft(sessionTitle);
                setEditingTitle(true);
              }}
              className="group flex min-w-0 items-center gap-1 text-[13px] font-medium text-foreground hover:underline underline-offset-4 cursor-pointer"
            >
              <span className="truncate max-w-[240px] lg:max-w-[320px]">{sessionTitle}</span>
              <Pencil className="h-3 w-3 shrink-0 text-muted-foreground opacity-0 transition-opacity group-hover:opacity-100" />
            </button>
          )}

          <div className="ml-1 hidden shrink-0 items-center gap-0.5 sm:flex">
            {parentSessionId ? (
              <button
                type="button"
                onClick={() => navigate(`/app/projects/${activeProjectId}/tasks/${parentSessionId}`)}
                className="inline-flex h-6 items-center gap-1 rounded-full border border-border/25 bg-sidebar px-2 font-mono text-[10.5px] text-muted-foreground hover:text-foreground cursor-pointer"
                title={parentSessionId}
              >
                {forkedFromMessageIndex !== null ? (
                  <GitFork className="h-3 w-3" />
                ) : (
                  <Copy className="h-3 w-3" />
                )}
                <span>
                  {forkedFromMessageIndex !== null
                    ? t('taskForkedFromBadge')
                    : t('taskCopiedFromBadge')}
                </span>
              </button>
            ) : null}

            <button
              type="button"
              disabled={!activeSessionId || duplicating}
              title={t('taskDuplicate')}
              onClick={() => void handleDuplicateTask()}
              className="inline-flex h-7 items-center gap-1 rounded-md px-2 text-[12px] text-foreground/85 hover:bg-sidebar-accent disabled:opacity-45 cursor-pointer"
            >
              {duplicating ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Copy className="h-3.5 w-3.5" />}
            </button>

            <button
              type="button"
              disabled={!activeSessionId}
              title={t('taskDetailShareReplay')}
              onClick={() => activeSessionId && setShareSessionId(activeSessionId)}
              className="inline-flex h-7 items-center gap-1 rounded-md px-2 text-[12px] text-foreground/85 hover:bg-sidebar-accent disabled:opacity-45 cursor-pointer"
            >
              <Share2 className="h-3.5 w-3.5" />
              <span className="hidden md:inline">{t('taskDetailShare')}</span>
            </button>

            <div ref={layoutMenuRef} className="relative">
              <button
                type="button"
                aria-expanded={layoutMenuOpen}
                onClick={() => setLayoutMenuOpen((v) => !v)}
                className="inline-flex h-7 items-center gap-1 rounded-md px-2 text-[12px] text-foreground/85 hover:bg-sidebar-accent cursor-pointer"
              >
                <SlidersHorizontal className="h-3.5 w-3.5" />
                <span className="hidden md:inline">{t('taskDetailLayout')}</span>
              </button>
              {layoutMenuOpen ? (
                <div className="absolute left-0 top-full z-50 mt-1 w-44 rounded-xl border border-border bg-popover p-1.5 text-[12px] text-popover-foreground shadow-xl">
                  <div className="px-2 py-1 font-mono text-[10px] uppercase tracking-wider text-muted-foreground">
                    {t('inspectorCustomizeLayout')}
                  </div>
                  {(
                    [
                      ['todo', t('inspectorPanelTodo')],
                      ['results', t('inspectorPanelResults')],
                      ['notes', t('inspectorLayoutNotes')],
                      ['compute', t('inspectorPanelCompute')],
                    ] as const
                  ).map(([key, label]) => (
                    <button
                      key={key}
                      type="button"
                      onClick={() => toggleLayoutPanel(key)}
                      className="flex w-full items-center justify-between rounded-md px-2 py-1.5 hover:bg-sidebar-accent cursor-pointer"
                    >
                      <span>{label}</span>
                      {layoutConfig[key] ? <Check className="h-3.5 w-3.5 text-foreground" /> : null}
                    </button>
                  ))}
                </div>
              ) : null}
            </div>
          </div>
        </div>

        {/* Right: Status Pill + Elapsed + Telemetry + Packages + Mobile Inspector Toggle */}
        <div className="flex shrink-0 items-center gap-1.5">
          <span
            data-testid="workspace-run-status-pill"
            data-status={runPillState}
            className={cn(
              'inline-flex shrink-0 items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11px] font-medium',
              runPillState === 'running'
                ? 'border-blue-500/30 bg-blue-500/10 text-blue-700 dark:text-blue-300'
                : runPillState === 'awaiting_approval'
                  ? 'border-amber-500/30 bg-amber-500/10 text-amber-800 dark:text-amber-300'
                  : runPillState === 'stopped'
                    ? 'border-amber-500/30 bg-amber-500/10 text-amber-800 dark:text-amber-300'
                    : runPillState === 'failed'
                      ? 'border-rose-500/30 bg-rose-500/10 text-rose-700 dark:text-rose-300'
                      : 'border-border/25 bg-sidebar text-muted-foreground',
            )}
          >
            {runPillState === 'running' ? (
              <Loader2 className="h-3 w-3 animate-spin" />
            ) : runPillState === 'stopped' ? (
              <Ban className="h-3 w-3" />
            ) : (
              <span
                className={cn(
                  'h-1.5 w-1.5 rounded-full',
                  runPillState === 'awaiting_approval'
                    ? 'bg-amber-500'
                    : runPillState === 'failed'
                      ? 'bg-rose-500'
                      : 'bg-emerald-500',
                )}
              />
            )}
            <span className="hidden sm:inline">
              {runPillState === 'running'
                ? t('statusRunning')
                : runPillState === 'awaiting_approval'
                  ? t('statusAwaitingApproval')
                  : runPillState === 'stopped'
                    ? t('statusStopped')
                    : runPillState === 'failed'
                      ? t('statusFailed')
                      : t('statusIdle')}
            </span>
            {elapsedLabel ? <span className="font-mono text-[10px] opacity-80">{elapsedLabel}</span> : null}
          </span>

          {/* Compact Telemetry Capsule */}
          <div
            data-testid="telemetry-capsule"
            className="hidden items-center gap-1.5 rounded-full border border-border/25 bg-sidebar/70 px-2.5 py-0.5 font-mono text-[10.5px] text-muted-foreground xl:inline-flex"
          >
            <span className="max-w-[120px] truncate text-foreground">{modelName}</span>
            <span aria-hidden="true">·</span>
            <span>{t('telemetryStepCount', { count: liveStepCount })}</span>
            {telemetry.totalTokens > 0 ? (
              <>
                <span aria-hidden="true">·</span>
                <span
                  className={cn(
                    contextPercent !== null && contextPercent >= 75 && 'font-semibold text-amber-700 dark:text-amber-300',
                  )}
                >
                  {formatCompactTokens(telemetry.totalTokens)}
                  {contextPercent !== null ? ` (${contextPercent}%)` : ''}
                </span>
              </>
            ) : null}
          </div>

          <button
            type="button"
            title={t('taskDetailDependencies')}
            onClick={() => setPackagesModalOpen(true)}
            className="inline-flex h-7 items-center gap-1 rounded-md border border-border/25 bg-card px-2 text-[11.5px] font-medium text-foreground hover:bg-sidebar-accent cursor-pointer"
          >
            <Package className="h-3.5 w-3.5 text-muted-foreground" />
            <span className="hidden lg:inline">{t('taskDetailDependencies')}</span>
          </button>

          <button
            type="button"
            aria-label={t('taskDetailToggleInspector')}
            onClick={() => setMobileWorkspaceOpen(!isMobileWorkspaceOpen)}
            className="inline-flex h-7 w-7 items-center justify-center rounded-md border border-border/25 bg-card text-foreground hover:bg-sidebar-accent md:hidden cursor-pointer"
          >
            <PanelRight className="h-4 w-4" />
          </button>
        </div>
      </header>

      {/* Slim Error Strip */}
      {errorMessage ? (
        <div
          data-testid="workspace-error-banner"
          className="flex shrink-0 items-center justify-between gap-2 border-b border-rose-500/25 bg-rose-500/10 px-4 py-1 text-[11.5px] text-rose-800 dark:text-rose-200"
        >
          <p className="truncate font-mono" title={errorMessage}>
            {errorMessage}
          </p>
          <button
            type="button"
            aria-label={t('dismissError')}
            onClick={clearErrorMessage}
            className="shrink-0 rounded p-0.5 hover:bg-rose-500/15 cursor-pointer"
          >
            <X className="h-3 w-3" />
          </button>
        </div>
      ) : null}

      {/* Main Workspace Body */}
      <div className="flex min-h-0 flex-1 overflow-hidden">
        {/* Resizable Split Pair: Center Thread | Optional Docked Multi-Tab Viewer */}
        <div ref={splitContainerRef} className="flex min-h-0 min-w-0 flex-1 overflow-hidden">
          <main
            id="center-pane"
            onDragEnter={handleDragEnter}
            onDragOver={handleDragOver}
            onDragLeave={handleDragLeave}
            onDrop={handleDrop}
            style={isViewerOpen ? { width: `${centerRatio}%` } : undefined}
            className={cn(
              'relative flex min-h-0 min-w-[300px] flex-col overflow-hidden bg-background',
              isViewerOpen ? 'hidden shrink-0 md:flex' : 'flex-1',
            )}
          >
            {/* OS File Drag-and-Drop Overlay */}
            {isDraggingFiles ? (
              <div
                data-testid="workspace-dropzone-overlay"
                className="pointer-events-none absolute inset-3 z-40 flex flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed border-primary bg-background/90 backdrop-blur-xs"
              >
                <Upload className="h-8 w-8 text-primary-text" />
                <div className="text-[14px] font-medium text-foreground">{t('taskDetailDropToUpload')}</div>
              </div>
            ) : null}

            {/* Scrollable Thread */}
            <div ref={scrollRef} onScroll={handleScroll} className="min-h-0 flex-1 overflow-y-auto px-4 py-5 sm:px-6">
              <div className="mx-auto max-w-[780px] space-y-5">
                <PlanApprovalCard />
                <GovernanceCaveatBanner />
                <AnalysisOverviewCard deliverables={deliverables} />

                {showCompactionNotice ? (
                  <div className="flex items-center justify-between gap-2 rounded-lg border border-border/20 bg-sidebar/50 px-3 py-1.5 text-[11.5px] text-muted-foreground">
                    <span>{t('compactionBarMessage')}</span>
                    <button
                      type="button"
                      disabled={isCompactingContext}
                      onClick={() => void compactCurrentSession()}
                      className="shrink-0 rounded-md border border-border/25 bg-card px-2 py-0.5 font-medium text-foreground hover:bg-sidebar-accent disabled:opacity-50 cursor-pointer"
                    >
                      {isCompactingContext ? t('compactionActionBusy') : t('compactionAction')}
                    </button>
                  </div>
                ) : null}

                {isLoading && turns.length === 0 ? (
                  <div className="flex items-center justify-center gap-2 py-16 text-[13px] text-muted-foreground">
                    <Loader2 className="h-4 w-4 animate-spin text-emerald-600 dark:text-emerald-400" />
                    <span>{t('taskDetailLoadingSession')}</span>
                  </div>
                ) : turns.length === 0 ? (
                  <div className="rounded-xl border border-dashed border-border/30 bg-sidebar/30 px-6 py-12 text-center text-[13.5px] text-muted-foreground">
                    {t('taskDetailEmptyConversation')}
                  </div>
                ) : (
                  turns.map((turn, turnIndex) => {
                    const isSupersededTurn = turnIndex < turns.length - 1;
                    const turnDone = hasCompletedAssistant(turn);

                    return (
                      <section key={turn.id} className="space-y-3.5">
                        {/* User Turn */}
                        {turn.user ? (
                          <div className="group flex flex-col items-end gap-1">
                            <div className="max-w-[88%] rounded-2xl border border-border/25 bg-sidebar px-4 py-3 text-[14px] leading-relaxed text-foreground whitespace-pre-wrap">
                              {turn.user.content}
                            </div>
                            <div className="flex items-center gap-1 pr-1 opacity-0 transition-opacity focus-within:opacity-100 group-hover:opacity-100 [@media(hover:none)]:opacity-100">
                              <button
                                type="button"
                                disabled={isStreaming}
                                title={t('taskDetailRetryPrompt')}
                                onClick={() => void retryMessage(turn.user!.content)}
                                className="rounded p-1 text-muted-foreground hover:bg-sidebar-accent hover:text-foreground disabled:opacity-40 cursor-pointer"
                              >
                                <RotateCcw className="h-3.5 w-3.5" />
                              </button>
                              <button
                                type="button"
                                title={t('taskDetailCopyPrompt')}
                                onClick={() => void handleCopyText(`u-${turn.user!.id}`, turn.user!.content, 'toastCopied')}
                                className="rounded p-1 text-muted-foreground hover:bg-sidebar-accent hover:text-foreground cursor-pointer"
                              >
                                <Copy className="h-3.5 w-3.5" />
                              </button>
                              <button
                                type="button"
                                title={t('commonOpen')}
                                onClick={() => prefillComposer(turn.user!.content)}
                                className="rounded p-1 text-muted-foreground hover:bg-sidebar-accent hover:text-foreground cursor-pointer"
                              >
                                <Pencil className="h-3.5 w-3.5" />
                              </button>
                            </div>
                          </div>
                        ) : null}

                        {/* Interleaved Traces & Assistant Messages */}
                        {turn.groupedNodes.map((node) => {
                          if (node.kind === 'trace-group') {
                            return (
                              <TraceAccordion
                                key={node.id}
                                traces={node.traces}
                                turnCompleted={turnDone}
                                isSupersededTurn={isSupersededTurn}
                                activeTraceId={activeTraceId}
                                focusedStepId={focusedStepId}
                                forceOpen={Boolean(isStreaming && turnIndex === turns.length - 1)}
                                onSelectTrace={handleOpenTraceTab}
                              />
                            );
                          }

                          if (node.kind !== 'message') return null;

                          const msg = node.message;
                          const isPendingEmpty = Boolean(msg.isPending && !msg.content.trim());
                          const isReviewing = reviewingMsgId === msg.id;

                          return (
                            <div key={node.id} className="space-y-2">
                              {isPendingEmpty ? (
                                <div className="flex items-center gap-2 py-1 text-[13px] text-muted-foreground">
                                  <Loader2 className="h-4 w-4 animate-spin text-primary-text" />
                                  <span>{msg.pendingLabel ?? t('taskDetailStreamingLabel')}</span>
                                </div>
                              ) : (
                                <MarkdownRenderer content={msg.content} density="chat" />
                              )}

                              {!msg.isPending && msg.content.trim() ? (
                                <div className="flex flex-wrap items-center gap-1 pt-0.5">
                                  <button
                                    type="button"
                                    data-testid="assistant-review-button"
                                    disabled={!activeSessionId || isReviewing}
                                    onClick={() => void handleReviewMessage(msg.id)}
                                    className="inline-flex h-7 items-center gap-1 rounded-md border border-border/25 bg-card px-2.5 text-[12px] font-medium text-foreground/90 hover:bg-sidebar-accent disabled:opacity-50 cursor-pointer"
                                  >
                                    {isReviewing ? (
                                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                                    ) : (
                                      <ShieldCheck className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" />
                                    )}
                                    <span>{isReviewing ? t('taskDetailReviewing') : t('taskDetailReview')}</span>
                                  </button>

                                  <button
                                    type="button"
                                    aria-label={t('taskDetailCopyMessage')}
                                    title={t('taskDetailCopyMessage')}
                                    onClick={() => void handleCopyText(msg.id, msg.content, 'taskDetailMessageCopied')}
                                    className="inline-flex h-7 items-center gap-1 rounded-md px-2 text-[12px] text-muted-foreground hover:bg-sidebar-accent hover:text-foreground cursor-pointer"
                                  >
                                    {copiedMessageId === msg.id ? (
                                      <Check className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" />
                                    ) : (
                                      <Copy className="h-3.5 w-3.5" />
                                    )}
                                  </button>

                                  {turn.user?.content.trim() ? (
                                    <button
                                      type="button"
                                      disabled={isStreaming}
                                      aria-label={t('taskDetailRetryTurn')}
                                      title={t('taskDetailRetryTurn')}
                                      onClick={() => void retryMessage(turn.user!.content)}
                                      className="inline-flex h-7 items-center gap-1 rounded-md px-2 text-[12px] text-muted-foreground hover:bg-sidebar-accent hover:text-foreground disabled:opacity-45 cursor-pointer"
                                    >
                                      <RotateCcw className="h-3.5 w-3.5" />
                                    </button>
                                  ) : null}

                                  <button
                                    type="button"
                                    aria-label={t('taskDetailExportMarkdown')}
                                    title={t('taskDetailExportMarkdown')}
                                    onClick={() => handleExportMarkdown(msg.content)}
                                    className="inline-flex h-7 items-center gap-1 rounded-md px-2 text-[12px] text-muted-foreground hover:bg-sidebar-accent hover:text-foreground cursor-pointer"
                                  >
                                    <Download className="h-3.5 w-3.5" />
                                    <span className="hidden sm:inline">{t('taskDetailExportMarkdown')}</span>
                                  </button>

                                  {(() => {
                                    const msgIdx = persistedMessageIndexById.get(msg.id);
                                    if (msgIdx === undefined) return null;
                                    const fb = feedbackMap[msgIdx];
                                    return (
                                      <>
                                        <button
                                          type="button"
                                          aria-label={t('feedbackUpAria')}
                                          title={t('feedbackUpAria')}
                                          onClick={() => void handleToggleFeedback(msgIdx, 'up')}
                                          className={cn(
                                            'inline-flex h-7 w-7 items-center justify-center rounded-md cursor-pointer',
                                            fb?.rating === 'up'
                                              ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300'
                                              : 'text-muted-foreground hover:bg-sidebar-accent hover:text-foreground',
                                          )}
                                        >
                                          <ThumbsUp className="h-3.5 w-3.5" />
                                        </button>
                                        <button
                                          type="button"
                                          aria-label={t('feedbackDownAria')}
                                          title={t('feedbackDownAria')}
                                          onClick={() => void handleToggleFeedback(msgIdx, 'down')}
                                          className={cn(
                                            'inline-flex h-7 w-7 items-center justify-center rounded-md cursor-pointer',
                                            fb?.rating === 'down'
                                              ? 'bg-rose-500/15 text-rose-700 dark:text-rose-300'
                                              : 'text-muted-foreground hover:bg-sidebar-accent hover:text-foreground',
                                          )}
                                        >
                                          <ThumbsDown className="h-3.5 w-3.5" />
                                        </button>
                                        <button
                                          type="button"
                                          disabled={isStreaming || forkingIdx !== null}
                                          aria-label={t('taskForkFromHere')}
                                          title={t('taskForkFromHere')}
                                          onClick={() => void handleForkFromMessage(msgIdx)}
                                          className="inline-flex h-7 items-center gap-1 rounded-md px-2 text-[12px] text-muted-foreground hover:bg-sidebar-accent hover:text-foreground disabled:opacity-45 cursor-pointer"
                                        >
                                          <GitFork className="h-3.5 w-3.5" />
                                          <span className="hidden md:inline">{t('taskForkFromHere')}</span>
                                        </button>
                                      </>
                                    );
                                  })()}
                                </div>
                              ) : null}

                              {(() => {
                                const msgIdx = persistedMessageIndexById.get(msg.id);
                                if (msgIdx === undefined || feedbackDraftIdx !== msgIdx) return null;
                                return (
                                  <div className="mt-1 flex max-w-[460px] items-center gap-1.5 rounded-lg border border-border/25 bg-sidebar/50 p-1.5">
                                    <input
                                      value={feedbackComment}
                                      onChange={(e) => setFeedbackComment(e.target.value)}
                                      placeholder={t('feedbackCommentPlaceholder')}
                                      className="h-7 flex-1 rounded bg-background px-2 text-[12px] text-foreground outline-none"
                                    />
                                    <button
                                      type="button"
                                      onClick={() => void handleSubmitFeedbackComment(msgIdx)}
                                      className="h-7 shrink-0 rounded bg-primary px-2.5 text-[11.5px] font-medium text-primary-foreground cursor-pointer"
                                    >
                                      {t('feedbackSubmit')}
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => setFeedbackDraftIdx(null)}
                                      className="h-7 w-7 shrink-0 rounded text-muted-foreground hover:bg-sidebar-accent cursor-pointer"
                                      aria-label={t('cancel')}
                                    >
                                      <X className="mx-auto h-3.5 w-3.5" />
                                    </button>
                                  </div>
                                );
                              })()}
                            </div>
                          );
                        })}
                      </section>
                    );
                  })
                )}

                {!isStreaming && followUps.length > 0 ? (
                  <div
                    data-testid="follow-up-suggestions"
                    className="space-y-2 border-t border-border/15 pt-4"
                  >
                    <div className="flex items-center gap-1.5 font-mono text-[10.5px] uppercase tracking-[0.08em] text-muted-foreground">
                      <Sparkles className="h-3 w-3" />
                      <span>{t('followUpsHeading')}</span>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {followUps.map((item) => (
                        <button
                          key={item.id}
                          type="button"
                          onClick={() => prefillComposer(item.prompt)}
                          className="inline-flex items-center gap-1.5 rounded-full border border-border/25 bg-card px-3 py-1.5 text-[12.5px] text-foreground transition hover:border-border hover:bg-accent/40 cursor-pointer"
                        >
                          <span>{item.label}</span>
                        </button>
                      ))}
                    </div>
                  </div>
                ) : null}
              </div>
            </div>

            {/* Anchored Scroll-to-Bottom Pill — sits cleanly ABOVE PromptComposer, NEVER over prose */}
            {showScrollToBottom ? (
              <div className="flex shrink-0 justify-center border-t border-border/10 bg-background py-1.5">
                <button
                  type="button"
                  data-testid="scroll-to-bottom-button"
                  onClick={() => scrollToBottom(true)}
                  className="inline-flex items-center gap-1.5 rounded-full border border-border/30 bg-card px-3 py-1 text-[11.5px] font-medium text-foreground shadow-sm hover:bg-sidebar-accent cursor-pointer"
                >
                  <ArrowDown className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" />
                  <span>{t('taskDetailJumpToLatest')}</span>
                </button>
              </div>
            ) : null}

            {/* Bottom PromptComposer */}
            <div className="shrink-0 bg-background px-4 pb-3 pt-1.5 sm:px-6">
              <div className="mx-auto max-w-[780px] space-y-1.5">
                <div className="flex items-center gap-1.5 px-1 text-[11.5px] text-muted-foreground">
                  <Sparkles className="h-3 w-3 shrink-0 text-primary-text" />
                  <span className="truncate">
                    {isStreaming ? t('taskDetailStreamingHint') : t('taskDetailShareHint')}
                  </span>
                </div>
                <PromptComposer variant="thread" />
              </div>
            </div>
          </main>

          {/* Resizable Split Handle + Docked Multi-Tab Viewer */}
          {isViewerOpen ? (
            <>
              <div
                role="separator"
                aria-orientation="vertical"
                onMouseDown={handleCenterSplitDrag}
                className="group relative hidden w-[1px] shrink-0 cursor-col-resize bg-border/60 md:block"
              >
                <div className="absolute inset-y-0 -left-1 -right-1 transition-colors group-hover:bg-primary/45" />
              </div>
              <DockedFileViewer
                traces={compactedTraces}
                onLocateTrace={handleLocateTrace}
                className="flex-1 min-w-[280px]"
              />
            </>
          ) : null}
        </div>

        {/* Desktop Right Resizable Inspector */}
        <div className="hidden h-full md:flex">
          <TaskInspector
            sessionTitle={sessionTitle}
            traces={compactedTraces}
            onLocateTrace={handleLocateTrace}
          />
        </div>
      </div>

      {/* Mobile Slide-Over Inspector Drawer (<768px) */}
      {isMobileWorkspaceOpen ? (
        <div className="fixed inset-0 z-50 flex justify-end md:hidden">
          <div
            className="absolute inset-0 bg-black/45 backdrop-blur-xs"
            onClick={() => setMobileWorkspaceOpen(false)}
          />
          <div className="relative z-10 flex h-full w-[min(92vw,360px)] flex-col border-l border-border bg-background shadow-2xl">
            <div className="oa-border-b flex h-11 shrink-0 items-center justify-between px-3">
              <span className="text-[13px] font-semibold text-foreground">{t('inspectorTitle')}</span>
              <button
                type="button"
                aria-label={t('close')}
                onClick={() => setMobileWorkspaceOpen(false)}
                className="rounded p-1 text-muted-foreground hover:bg-sidebar-accent hover:text-foreground cursor-pointer"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="min-h-0 flex-1 overflow-hidden">
              <TaskInspector
                sessionTitle={sessionTitle}
                traces={compactedTraces}
                onLocateTrace={handleLocateTrace}
                onAfterSelect={() => setMobileWorkspaceOpen(false)}
                isMobileDrawer
                className="w-full"
              />
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
