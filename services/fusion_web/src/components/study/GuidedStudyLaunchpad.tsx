import { type ChangeEvent, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  ClipboardCheck,
  FileSpreadsheet,
  FlaskConical,
  Loader2,
  Play,
  ShieldCheck,
  Upload,
} from 'lucide-react';
import {
  ApiStatusError,
  fusionClient,
  type ApiProjectFile,
  type ApiStudyPreflightResponse,
} from '../../api/fusionClient';
import { formatCheckName } from '../../domain/qualityChecks';
import type { StudyDesignContext, StudyModality } from '../../domain/agentEvents';
import { mapFileToArtifact, persistActiveProjectId, persistActiveSessionId } from '../../store/storeHelpers';
import { useOmicsStore } from '../../store/useOmicsStore';
import { storeRuntime } from '../../store/slices/runtimeContext';
import { useUiStore } from '../../store/uiStore';
import { useI18n } from '../../i18n';
import { cn } from '../../lib/utils';

export interface GuidedStudyLaunchpadProps {
  projectId: string;
  onLaunched: (payload: { sessionId: string; projectId: string }) => void;
  onAssetsChanged?: () => void;
}

export function GuidedStudyLaunchpad({ projectId, onLaunched, onAssetsChanged }: GuidedStudyLaunchpadProps) {
  const { t, locale } = useI18n();
  const pushToast = useUiStore((state) => state.pushToast);
  const isStreaming = useOmicsStore((state) => state.isStreaming);

  const [modality, setModality] = useState<StudyModality>('bulk_rna_seq');
  const [organism, setOrganism] = useState('Homo sapiens');
  const [studyType, setStudyType] = useState<'observational' | 'experimental' | 'clinical'>('observational');
  const [question, setQuestion] = useState('');

  const [driveFiles, setDriveFiles] = useState<ApiProjectFile[]>([]);
  const driveRequest = useRef(0);
  const [loadingFiles, setLoadingFiles] = useState(false);
  const [uploading, setUploading] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const [conflictingName, setConflictingName] = useState('');
  const [matrixFileId, setMatrixFileId] = useState('');
  const [metadataFileId, setMetadataFileId] = useState('');

  const [conditionCol, setConditionCol] = useState('');
  const [testLevel, setTestLevel] = useState('');
  const [refLevel, setRefLevel] = useState('');
  const [subjectCol, setSubjectCol] = useState('');
  const [batchCol, setBatchCol] = useState('');

  const [preflight, setPreflight] = useState<ApiStudyPreflightResponse | null>(null);
  const [validatedDesignKey, setValidatedDesignKey] = useState('');
  const preflightRequest = useRef(0);
  const [preflightFailed, setPreflightFailed] = useState(false);
  const [runningPreflight, setRunningPreflight] = useState(false);
  const [launching, setLaunching] = useState(false);

  const allowSingleFile = modality === 'clinical_survival';
  const hasValidFilePair = Boolean(
    matrixFileId && metadataFileId && (matrixFileId !== metadataFileId || allowSingleFile),
  );

  const buildDesignKey = useCallback(
    (
      mod: StudyModality,
      matId: string,
      metaId: string,
      cond: string,
      tLvl: string,
      rLvl: string,
      subj: string,
      batch: string,
    ) => JSON.stringify([mod, matId, metaId, cond.trim(), tLvl, rLvl, subj.trim(), batch.trim()]),
    [],
  );

  const currentDesignKey = useMemo(
    () =>
      buildDesignKey(modality, matrixFileId, metadataFileId, conditionCol, testLevel, refLevel, subjectCol, batchCol),
    [buildDesignKey, modality, matrixFileId, metadataFileId, conditionCol, testLevel, refLevel, subjectCol, batchCol],
  );

  const tabularFiles = useMemo(
    () =>
      driveFiles.filter((f) => {
        const lower = f.name.toLowerCase();
        return lower.endsWith('.csv') || lower.endsWith('.tsv');
      }),
    [driveFiles],
  );

  const loadDriveFiles = useCallback(async () => {
    if (!projectId) return;
    const request = ++driveRequest.current;
    setLoadingFiles(true);
    try {
      const files = await fusionClient.listProjectFiles(projectId);
      if (request === driveRequest.current) setDriveFiles(files.filter((file) => file.project_id === projectId));
    } catch {
      if (request === driveRequest.current) setDriveFiles([]);
    } finally {
      if (request === driveRequest.current) setLoadingFiles(false);
    }
  }, [projectId]);

  useEffect(() => {
    void loadDriveFiles();
    return () => {
      driveRequest.current += 1;
      preflightRequest.current += 1;
    };
  }, [loadDriveFiles]);

  // Auto-select obvious matrix + metadata files if present and unselected
  useEffect(() => {
    // An existing file with a rejected upload's name must be selected explicitly.
    if (tabularFiles.length === 0 || tabularFiles.some((file) => file.name === conflictingName)) return;
    if (tabularFiles.length === 1 && allowSingleFile) {
      if (!matrixFileId) setMatrixFileId(tabularFiles[0].id);
      if (!metadataFileId) setMetadataFileId(tabularFiles[0].id);
      return;
    }
    if (tabularFiles.length < 2) return;
    if (!matrixFileId) {
      const candidateMatrix =
        tabularFiles.find((f) => /count|matrix|expr|abund|intens/i.test(f.name)) ?? tabularFiles[0];
      if (candidateMatrix) setMatrixFileId(candidateMatrix.id);
    }
    if (!metadataFileId) {
      const candidateMeta =
        tabularFiles.find((f) => /meta|pheno|sample|clin|cohort/i.test(f.name) && f.id !== matrixFileId) ??
        tabularFiles.find((f) => f.id !== matrixFileId);
      if (candidateMeta) setMetadataFileId(candidateMeta.id);
    }
  }, [tabularFiles, matrixFileId, metadataFileId, allowSingleFile, conflictingName]);

  const handleUploadTabular = async (event: ChangeEvent<HTMLInputElement>) => {
    const selected = Array.from(event.target.files ?? []);
    event.target.value = '';
    const ownsProject = () => fileInputRef.current && useOmicsStore.getState().activeProjectId === projectId;
    if (!selected.length || uploading || launching || !ownsProject()) return;
    setUploading(true);
    let done = 0;
    try {
      for (const file of selected) {
        await fusionClient.uploadProjectFile(projectId, file, 'uploads', false);
        if (!ownsProject()) return;
        done += 1;
      }
      pushToast(t('driveUploaded', { name: selected.map((file) => file.name).join(', ') }), 'success');
    } catch (err) {
      if (!ownsProject()) return;
      const name = selected[done].name;
      const conflict = err instanceof ApiStatusError && err.status === 409;
      if (conflict) {
        setConflictingName(name);
        if (tabularFiles.some((file) => file.id === matrixFileId && file.name === name)) setMatrixFileId('');
        if (tabularFiles.some((file) => file.id === metadataFileId && file.name === name)) setMetadataFileId('');
      }
      const message = conflict
        ? t('driveFileConflict', { name })
        : t('toastActionFailed', { message: `${name}: ${err instanceof Error ? err.message : String(err)}` });
      pushToast(
        selected.length > 1 ? t('driveBatchProgress', { done, total: selected.length, message }) : message,
        'error',
      );
    } finally {
      if (done && ownsProject()) {
        onAssetsChanged?.();
        await loadDriveFiles();
      }
      setUploading(false);
    }
  };

  const executePreflight = useCallback(
    async (opts?: { overrideCondition?: string; overrideContrast?: [string, string] | null }) => {
      if (
        !projectId ||
        !matrixFileId ||
        !metadataFileId ||
        (matrixFileId === metadataFileId && modality !== 'clinical_survival')
      ) {
        return;
      }
      const requestId = ++preflightRequest.current;
      setPreflightFailed(false);
      setRunningPreflight(true);
      try {
        const effCondition = (opts?.overrideCondition ?? conditionCol).trim() || null;
        const effContrast =
          opts?.overrideContrast !== undefined
            ? opts.overrideContrast
            : testLevel && refLevel && testLevel !== refLevel
              ? ([testLevel, refLevel] as [string, string])
              : null;
        const covs = [subjectCol.trim(), batchCol.trim()].filter((c) => c.length > 0 && c !== effCondition);
        const res = await fusionClient.runStudyPreflight(projectId, {
          modality,
          organism: organism.trim() || 'Homo sapiens',
          primary_question: question.trim(),
          study_type: studyType,
          matrix_project_file_id: matrixFileId,
          metadata_project_file_id: metadataFileId,
          condition_col: effCondition,
          contrast: effContrast,
          subject_col: subjectCol.trim() || null,
          batch_col: batchCol.trim() || null,
          covariates: covs,
          min_replicates: 2,
        });
        if (requestId !== preflightRequest.current) return;
        setPreflight(res);
        setValidatedDesignKey(
          buildDesignKey(
            modality,
            matrixFileId,
            metadataFileId,
            effCondition ?? '',
            effContrast?.[0] ?? '',
            effContrast?.[1] ?? '',
            subjectCol,
            batchCol,
          ),
        );
        // Auto-populate condition & contrast levels on initial column discovery
        if (!effCondition && res.suggested_condition_col) {
          const suggestedCol = res.suggested_condition_col;
          const levelKeys = Object.keys(res.column_levels[suggestedCol] ?? {});
          setConditionCol(suggestedCol);
          if (levelKeys.length >= 2) {
            const nextTest = levelKeys[0];
            const nextRef = levelKeys[1];
            setTestLevel(nextTest);
            setRefLevel(nextRef);
            const followUp = await fusionClient.runStudyPreflight(projectId, {
              modality,
              organism: organism.trim() || 'Homo sapiens',
              primary_question: question.trim(),
              study_type: studyType,
              matrix_project_file_id: matrixFileId,
              metadata_project_file_id: metadataFileId,
              condition_col: suggestedCol,
              contrast: [nextTest, nextRef],
              subject_col: subjectCol.trim() || null,
              batch_col: batchCol.trim() || null,
              covariates: covs,
              min_replicates: 2,
            });
            if (requestId !== preflightRequest.current) return;
            setPreflight(followUp);
            setValidatedDesignKey(
              buildDesignKey(
                modality,
                matrixFileId,
                metadataFileId,
                suggestedCol,
                nextTest,
                nextRef,
                subjectCol,
                batchCol,
              ),
            );
          }
        }
      } catch (err) {
        if (requestId !== preflightRequest.current) return;
        setPreflightFailed(true);
        pushToast(t('toastActionFailed', { message: err instanceof Error ? err.message : String(err) }), 'error');
      } finally {
        if (requestId === preflightRequest.current) setRunningPreflight(false);
      }
    },
    [
      projectId,
      matrixFileId,
      metadataFileId,
      conditionCol,
      testLevel,
      refLevel,
      subjectCol,
      batchCol,
      modality,
      organism,
      question,
      studyType,
      buildDesignKey,
      pushToast,
      t,
    ],
  );

  // Automatically inspect columns when matrix & metadata pair changes
  useEffect(() => {
    preflightRequest.current += 1;
    setRunningPreflight(false);
    setPreflightFailed(false);
    if (hasValidFilePair) {
      setPreflight(null);
      setValidatedDesignKey('');
      setConditionCol('');
      setTestLevel('');
      setRefLevel('');
      void executePreflight({ overrideCondition: '', overrideContrast: null });
    } else {
      setPreflight(null);
      setValidatedDesignKey('');
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [matrixFileId, metadataFileId, modality]);

  // Re-run deterministic pre-flight automatically whenever design factors change after discovery
  useEffect(() => {
    if (
      !preflight ||
      preflightFailed ||
      runningPreflight ||
      !hasValidFilePair ||
      !conditionCol ||
      !testLevel ||
      !refLevel ||
      testLevel === refLevel ||
      currentDesignKey === validatedDesignKey
    ) {
      return;
    }
    void executePreflight();
  }, [
    preflight,
    preflightFailed,
    runningPreflight,
    hasValidFilePair,
    conditionCol,
    testLevel,
    refLevel,
    currentDesignKey,
    validatedDesignKey,
    executePreflight,
  ]);

  const availableConditionLevels = useMemo(() => {
    if (!preflight || !conditionCol) return [] as string[];
    return Object.keys(preflight.column_levels[conditionCol] ?? {});
  }, [preflight, conditionCol]);

  const handleConditionColChange = (nextCol: string) => {
    setConditionCol(nextCol);
    const levels = Object.keys(preflight?.column_levels[nextCol] ?? {});
    if (levels.length >= 2) {
      setTestLevel(levels[0]);
      setRefLevel(levels[1]);
    } else {
      setTestLevel('');
      setRefLevel('');
    }
  };

  const currentPreflight =
    hasValidFilePair && !runningPreflight && !preflightFailed && currentDesignKey === validatedDesignKey;
  const passedPreflight = Boolean(
    currentPreflight &&
      preflight?.ready_to_launch &&
      !preflight.has_hard_fail &&
      conditionCol &&
      testLevel &&
      refLevel &&
      testLevel !== refLevel,
  );
  const canLaunch = passedPreflight && !launching && !isStreaming && !uploading && !loadingFiles;

  const handleLaunchGovernedStudy = async () => {
    const matrix = tabularFiles.find((file) => file.id === matrixFileId);
    const metadata = tabularFiles.find((file) => file.id === metadataFileId);
    if (!canLaunch || !matrix || !metadata) return;
    if (matrix.id !== metadata.id && matrix.name === metadata.name) {
      pushToast(t('launchpadDuplicateName', { name: matrix.name }), 'error');
      return;
    }
    const generation = storeRuntime.activeStreamGeneration;
    const previousSession = useOmicsStore.getState().activeSessionId;
    const ownsLaunch = () =>
      fileInputRef.current &&
      useOmicsStore.getState().activeProjectId === projectId &&
      useOmicsStore.getState().activeSessionId === previousSession &&
      generation === storeRuntime.activeStreamGeneration;
    if (!ownsLaunch()) return;
    setLaunching(true);
    let importing = '';
    try {
      const session = await fusionClient.createSession(projectId);
      if (!ownsLaunch() || (session.project_id && session.project_id !== projectId)) return;
      // Keep a partially imported task discoverable without switching away from the current task.
      useOmicsStore.setState((state) => ({
        sessions: [session, ...state.sessions.filter((item) => item.id !== session.id)],
      }));
      importing = matrix.name;
      const matrixStored = await fusionClient.importProjectFileToSession(session.id, matrix.id, false);
      if (!ownsLaunch()) return;
      importing = metadata.name;
      const metadataStored =
        metadata.id === matrix.id
          ? matrixStored
          : await fusionClient.importProjectFileToSession(session.id, metadata.id, false);
      if (!ownsLaunch()) return;
      importing = '';

      const cleanQuestion = question.trim() || `${modality} (${testLevel} vs ${refLevel})`;
      const cleanSubject = subjectCol.trim() || null;
      const cleanBatch = batchCol.trim() || null;
      const covariates = Array.from(
        new Set([cleanSubject, cleanBatch].filter((item): item is string => Boolean(item && item !== conditionCol))),
      );

      await fusionClient.saveSessionContract(session.id, {
        project_id: projectId,
        session_id: session.id,
        primary_question: cleanQuestion,
        study_type: studyType,
        modality,
        organism: organism.trim() || 'Homo sapiens',
        known_batches: cleanBatch ? [cleanBatch] : [],
        minimum_replicates_per_group: 2,
      });

      if (!ownsLaunch()) return;
      const designContext: StudyDesignContext = {
        modality,
        organism: organism.trim() || 'Homo sapiens',
        matrix_file_id: matrixStored.id,
        metadata_file_id: metadataStored.id,
        condition_col: conditionCol,
        contrast: [testLevel, refLevel],
        subject_col: cleanSubject,
        covariates,
      };

      const uniqueStored = metadataStored.id === matrixStored.id ? [matrixStored] : [matrixStored, metadataStored];
      const mappedFiles = uniqueStored.map(mapFileToArtifact);
      useOmicsStore.getState().startNewSession();
      persistActiveSessionId(session.id);
      persistActiveProjectId(projectId);
      useOmicsStore.setState((state) => ({
        activeSessionId: session.id,
        loadedSessionId: session.id,
        activeProjectId: projectId,
        sessions: [
          { ...session, title: cleanQuestion.slice(0, 120) },
          ...state.sessions.filter((item) => item.id !== session.id),
        ],
        cloudFiles: mappedFiles,
        pendingMessageFiles: uniqueStored.map((item) => item.path),
        scientificReport: null,
      }));

      const prompt = t('launchpadPromptTemplate', {
        modality,
        question: cleanQuestion,
        test: testLevel,
        ref: refLevel,
        cond: conditionCol,
      });

      let navigated = false;
      const goTask = () => {
        if (navigated) return;
        navigated = true;
        onLaunched({ sessionId: session.id, projectId });
      };
      void useOmicsStore.getState().submitMessage(prompt, designContext, goTask);
      goTask();
    } catch (err) {
      if (!ownsLaunch()) return;
      pushToast(
        importing && err instanceof ApiStatusError && err.status === 409
          ? t('taskFileConflict', { name: importing })
          : t('toastActionFailed', { message: err instanceof Error ? err.message : String(err) }),
        'error',
      );
    } finally {
      setLaunching(false);
    }
  };

  const modalityOptions: Array<{ value: StudyModality; label: string }> = [
    { value: 'bulk_rna_seq', label: t('launchpadModalityBulkRna') },
    { value: 'single_cell', label: t('launchpadModalitySingleCell') },
    { value: 'clinical_survival', label: t('launchpadModalityClinicalSurvival') },
    { value: 'proteomics', label: t('launchpadModalityProteomics') },
    { value: 'metabolomics', label: t('launchpadModalityMetabolomics') },
    { value: 'spatial', label: t('launchpadModalitySpatial') },
    { value: 'epigenomics', label: t('launchpadModalityEpigenomics') },
    { value: 'genomics', label: t('launchpadModalityGenomics') },
  ];

  return (
    <div data-testid="guided-study-launchpad" className="oa-box space-y-5 rounded-2xl bg-card p-5 sm:p-6">
      {/* Launchpad Header */}
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-hairline pb-4">
        <div className="min-w-0 flex-1">
          <div className="oa-seal-badge mb-2 inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 font-mono text-[10.5px] font-semibold">
            <ClipboardCheck className="h-3 w-3" aria-hidden="true" />
            <span>ResearchContract · StudyDesign</span>
          </div>
          <h2 className="font-serif text-[21px] leading-snug text-foreground">{t('launchpadTitle')}</h2>
          <p className="mt-1 text-[12.5px] leading-relaxed text-muted-foreground">{t('launchpadSubtitle')}</p>
        </div>

        <div>
          <input
            ref={fileInputRef}
            type="file"
            accept=".csv,.tsv,text/csv,text/tab-separated-values"
            multiple
            className="hidden"
            onChange={(e) => void handleUploadTabular(e)}
          />
          <button
            type="button"
            disabled={uploading || launching}
            onClick={() => fileInputRef.current?.click()}
            className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-border/25 bg-sidebar px-3 text-[12px] font-medium text-foreground transition hover:bg-sidebar-accent disabled:opacity-50"
          >
            {uploading ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Upload className="h-3.5 w-3.5 text-primary-text" />
            )}
            <span>{t('launchpadUploadCsvBtn')}</span>
          </button>
        </div>
      </div>

      {/* Step 1: Modality & Research Question */}
      <div className="space-y-3">
        <div className="flex items-center gap-1.5 font-mono text-[11px] font-semibold uppercase tracking-wider text-primary-text">
          <FlaskConical className="h-3.5 w-3.5" />
          <span>{t('launchpadStep1Label')}</span>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <label className="block space-y-1 text-[12.5px]">
            <span className="font-medium text-foreground">{t('launchpadModalityLabel')}</span>
            <select
              data-testid="launchpad-modality-select"
              value={modality}
              onChange={(e) => setModality(e.target.value as StudyModality)}
              className="h-9 w-full rounded-lg border border-border/30 bg-background px-2.5 text-[12.5px] text-foreground outline-none focus:border-border"
            >
              {modalityOptions.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </label>

          <label className="block space-y-1 text-[12.5px]">
            <span className="font-medium text-foreground">{t('launchpadStudyTypeLabel')}</span>
            <select
              value={studyType}
              onChange={(e) => setStudyType(e.target.value as 'observational' | 'experimental' | 'clinical')}
              className="h-9 w-full rounded-lg border border-border/30 bg-background px-2.5 text-[12.5px] text-foreground outline-none focus:border-border"
            >
              <option value="observational">{t('launchpadStudyTypeObservational')}</option>
              <option value="experimental">{t('launchpadStudyTypeExperimental')}</option>
              <option value="clinical">{t('launchpadStudyTypeClinical')}</option>
            </select>
          </label>

          <label className="block space-y-1 text-[12.5px]">
            <span className="font-medium text-foreground">{t('launchpadOrganismLabel')}</span>
            <input
              value={organism}
              onChange={(e) => setOrganism(e.target.value)}
              className="h-9 w-full rounded-lg border border-border/30 bg-background px-2.5 text-[12.5px] text-foreground outline-none focus:border-border"
            />
          </label>
        </div>

        <label className="block space-y-1 text-[12.5px]">
          <span className="font-medium text-foreground">{t('launchpadQuestionLabel')}</span>
          <textarea
            rows={2}
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder={t('launchpadQuestionPlaceholder')}
            className="w-full resize-y rounded-lg border border-border/30 bg-background px-3 py-2 text-[12.5px] text-foreground placeholder:text-muted-foreground outline-none focus:border-border"
          />
        </label>
      </div>

      {/* Step 2: Bind Shared Drive Matrix & Metadata */}
      <div className="space-y-3 border-t border-hairline pt-4">
        <div className="flex items-center gap-1.5 font-mono text-[11px] font-semibold uppercase tracking-wider text-primary-text">
          <FileSpreadsheet className="h-3.5 w-3.5" />
          <span>{t('launchpadStep2Label')}</span>
        </div>

        {loadingFiles ? (
          <div className="flex items-center gap-2 py-2 text-[12.5px] text-muted-foreground">
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
            <span>{t('commonLoading')}</span>
          </div>
        ) : tabularFiles.length === 0 ? (
          <div className="rounded-xl border border-dashed border-border/30 bg-sidebar/40 px-4 py-4 text-[12.5px] text-muted-foreground">
            {t('launchpadNoDriveCsvHint')}
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label className="block space-y-1 text-[12.5px]">
              <span className="font-medium text-foreground">{t('launchpadMatrixFileLabel')}</span>
              <select
                data-testid="launchpad-matrix-select"
                value={matrixFileId}
                onChange={(e) => setMatrixFileId(e.target.value)}
                className="h-9 w-full rounded-lg border border-border/30 bg-background px-2.5 font-mono text-[12px] text-foreground outline-none focus:border-border"
              >
                <option value="">{t('launchpadSelectFilePlaceholder')}</option>
                {tabularFiles.map((f) => (
                  <option key={f.id} value={f.id}>
                    {f.name}
                  </option>
                ))}
              </select>
            </label>

            <label className="block space-y-1 text-[12.5px]">
              <span className="font-medium text-foreground">{t('launchpadMetadataFileLabel')}</span>
              <select
                data-testid="launchpad-metadata-select"
                value={metadataFileId}
                onChange={(e) => setMetadataFileId(e.target.value)}
                className="h-9 w-full rounded-lg border border-border/30 bg-background px-2.5 font-mono text-[12px] text-foreground outline-none focus:border-border"
              >
                <option value="">{t('launchpadSelectFilePlaceholder')}</option>
                {tabularFiles.map((f) => (
                  <option key={f.id} value={f.id}>
                    {f.name}
                  </option>
                ))}
              </select>
            </label>
          </div>
        )}
      </div>

      {/* Step 3: Design Factors & Pre-flight Results */}
      {preflight ? (
        <div className="space-y-3.5 border-t border-hairline pt-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 font-mono text-[11px] font-semibold uppercase tracking-wider text-primary-text">
              <ShieldCheck className="h-3.5 w-3.5" />
              <span>{t('launchpadStep3Label')}</span>
            </div>
            <span className="font-mono text-[11.5px] text-muted-foreground">
              {t('launchpadSummaryDimensions', {
                features: preflight.feature_count,
                samples: preflight.sample_count,
                matched: preflight.matched_samples,
              })}
            </span>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <label className="block space-y-1 text-[12px]">
              <span className="font-medium text-foreground">{t('launchpadConditionColLabel')}</span>
              <select
                data-testid="launchpad-condition-select"
                value={conditionCol}
                onChange={(e) => handleConditionColChange(e.target.value)}
                className="h-8.5 w-full rounded-lg border border-border/30 bg-background px-2 font-mono text-[12px] text-foreground outline-none focus:border-border"
              >
                <option value="">—</option>
                {preflight.metadata_columns.map((col) => (
                  <option key={col} value={col}>
                    {col}
                  </option>
                ))}
              </select>
            </label>

            <label className="block space-y-1 text-[12px]">
              <span className="font-medium text-foreground">{t('launchpadTestLevelLabel')}</span>
              <select
                data-testid="launchpad-test-select"
                value={testLevel}
                onChange={(e) => setTestLevel(e.target.value)}
                className="h-8.5 w-full rounded-lg border border-border/30 bg-background px-2 font-mono text-[12px] text-foreground outline-none focus:border-border"
              >
                <option value="">—</option>
                {availableConditionLevels.map((lvl) => (
                  <option key={lvl} value={lvl}>
                    {lvl}
                  </option>
                ))}
              </select>
            </label>

            <label className="block space-y-1 text-[12px]">
              <span className="font-medium text-foreground">{t('launchpadRefLevelLabel')}</span>
              <select
                data-testid="launchpad-ref-select"
                value={refLevel}
                onChange={(e) => setRefLevel(e.target.value)}
                className="h-8.5 w-full rounded-lg border border-border/30 bg-background px-2 font-mono text-[12px] text-foreground outline-none focus:border-border"
              >
                <option value="">—</option>
                {availableConditionLevels.map((lvl) => (
                  <option key={lvl} value={lvl}>
                    {lvl}
                  </option>
                ))}
              </select>
            </label>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label className="block space-y-1 text-[12px]">
              <span className="font-medium text-foreground">{t('launchpadSubjectColLabel')}</span>
              <select
                value={subjectCol}
                onChange={(e) => setSubjectCol(e.target.value)}
                className="h-8.5 w-full rounded-lg border border-border/30 bg-background px-2 font-mono text-[12px] text-foreground outline-none focus:border-border"
              >
                <option value="">{t('launchpadNoneOption')}</option>
                {preflight.metadata_columns
                  .filter((col) => col !== conditionCol)
                  .map((col) => (
                    <option key={col} value={col}>
                      {col}
                    </option>
                  ))}
              </select>
            </label>

            <label className="block space-y-1 text-[12px]">
              <span className="font-medium text-foreground">{t('launchpadBatchColLabel')}</span>
              <select
                value={batchCol}
                onChange={(e) => setBatchCol(e.target.value)}
                className="h-8.5 w-full rounded-lg border border-border/30 bg-background px-2 font-mono text-[12px] text-foreground outline-none focus:border-border"
              >
                <option value="">{t('launchpadNoneOption')}</option>
                {preflight.metadata_columns
                  .filter((col) => col !== conditionCol)
                  .map((col) => (
                    <option key={col} value={col}>
                      {col}
                    </option>
                  ))}
              </select>
            </label>
          </div>

          {/* Pre-flight Check List */}
          <div className="space-y-2 rounded-xl border border-hairline bg-sidebar/40 p-3.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                {!currentPreflight || (!preflight.has_hard_fail && !passedPreflight) ? (
                  <span role="status" className="text-xs font-medium text-muted-foreground">
                    {runningPreflight ? t('launchpadRunningPreflight') : t('launchpadIncompleteBadge')}
                  </span>
                ) : preflight.has_hard_fail ? (
                  <span className="inline-flex items-center gap-1 rounded-full border border-destructive/40 bg-destructive/10 px-2.5 py-0.5 text-[11px] font-semibold text-destructive">
                    <AlertCircle className="h-3.5 w-3.5" />
                    <span>{t('launchpadBlockedBadge')}</span>
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 rounded-full border border-emerald-600/35 bg-emerald-600/10 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-800 dark:text-emerald-300">
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    <span>{t('launchpadPassBadge')}</span>
                  </span>
                )}
                {currentPreflight && preflight.warning_count > 0 ? (
                  <span className="oa-seal-badge inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-medium">
                    <AlertTriangle className="h-3 w-3" />
                    <span>{t('launchpadWarnBadge', { count: preflight.warning_count })}</span>
                  </span>
                ) : null}
              </div>

              <button
                type="button"
                data-testid="launchpad-run-preflight-btn"
                disabled={runningPreflight}
                onClick={() => void executePreflight()}
                className="inline-flex h-7 items-center gap-1.5 rounded-lg border border-border/30 bg-card px-2.5 text-[11.5px] font-medium text-foreground transition hover:bg-sidebar-accent disabled:opacity-50"
              >
                {runningPreflight ? <Loader2 className="h-3 w-3 animate-spin" /> : null}
                <span>{runningPreflight ? t('launchpadRunningPreflight') : t('launchpadRunPreflightBtn')}</span>
              </button>
            </div>

            <ul className="space-y-1.5 pt-1 text-[12px]">
              {currentPreflight &&
                preflight.checks.map((chk, idx) => (
                  <li
                    key={`${chk.check_name}-${idx}`}
                    className="flex items-start gap-2 rounded-lg bg-card/70 px-2.5 py-1.5"
                  >
                    {!chk.passed && chk.severity === 'HARD_FAIL' ? (
                      <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-destructive" />
                    ) : !chk.passed || chk.severity === 'WARN' ? (
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-seal" />
                    ) : (
                      <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-700 dark:text-emerald-400" />
                    )}
                    <div className="min-w-0 flex-1">
                      <span className="font-mono text-[11px] font-semibold text-foreground">
                        {formatCheckName(chk.check_name, locale === 'zh')}
                      </span>
                      <span className="ml-2 text-muted-foreground">{chk.message}</span>
                    </div>
                  </li>
                ))}
            </ul>
          </div>
        </div>
      ) : null}

      {/* Footer Actions */}
      <div className="flex flex-wrap items-center justify-end gap-2.5 border-t border-hairline pt-4">
        {!preflight && hasValidFilePair ? (
          <button
            type="button"
            disabled={runningPreflight}
            onClick={() => void executePreflight()}
            className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-border/35 bg-card px-4 text-[13px] font-medium text-foreground transition hover:bg-sidebar-accent disabled:opacity-50"
          >
            {runningPreflight ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
            <span>{t('launchpadRunPreflightBtn')}</span>
          </button>
        ) : null}

        <button
          type="button"
          data-testid="launchpad-launch-btn"
          disabled={!canLaunch}
          onClick={() => void handleLaunchGovernedStudy()}
          className={cn(
            'inline-flex h-9 items-center gap-2 rounded-lg border border-primary bg-primary px-4 text-[13px] font-medium text-primary-foreground transition hover:brightness-95 disabled:cursor-not-allowed disabled:opacity-50',
          )}
        >
          {launching ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5 fill-current" />}
          <span>{launching ? t('launchpadLaunching') : t('launchpadLaunchBtn')}</span>
        </button>
      </div>
    </div>
  );
}
