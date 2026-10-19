import { useEffect, useMemo, useState } from 'react';
import { AlertTriangle, FileSpreadsheet, FlaskConical, X } from 'lucide-react';
import { ApiStatusError, fusionClient } from '../../api/fusionClient';
import type { StudyDesignContext, StudyModality } from '../../domain/agentEvents';
import { useBiomniStore } from '../../store/useBiomniStore';

interface ExperimentalDesignWizardModalProps {
  isOpen: boolean;
  onClose: () => void;
}

const MODALITIES: Array<{ value: StudyModality; label: string }> = [
  { value: 'bulk_rna_seq', label: 'Bulk RNA-seq' },
  { value: 'metabolomics', label: '代谢组' },
  { value: 'proteomics', label: '蛋白组' },
  { value: 'single_cell', label: '单细胞组学' },
  { value: 'spatial', label: '空间组学' },
  { value: 'epigenomics', label: '表观组学' },
  { value: 'genomics', label: '基因组学' },
  { value: 'unspecified', label: '其他 / 暂未分类' },
];

const inputClass = 'mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-blue-500 focus:outline-none';

function uniqueColumns(value: string): string[] {
  return [...new Set(value.split(',').map((item) => item.trim()).filter(Boolean))];
}

type PreviewTable = { columns: string[]; rows: string[][] };

function previewTable(value: unknown): PreviewTable | null {
  if (!value || typeof value !== 'object') return null;
  const record = value as { kind?: unknown; columns?: unknown; rows?: unknown };
  if (record.kind !== 'table' || !Array.isArray(record.columns) || !Array.isArray(record.rows)) return null;
  const columns = record.columns.map(String);
  const rows = record.rows
    .filter((row): row is unknown[] => Array.isArray(row))
    .map((row) => row.map(String));
  return columns.length > 0 ? { columns, rows } : null;
}

function likelyConditionColumns(table: PreviewTable): Array<{ name: string; values: string[] }> {
  const preferred = /condition|group|treatment|treated|control|status|arm|dex/i;
  const candidates = table.columns
    .map((name, index) => {
      const values = [...new Set(table.rows.map((row) => row[index]).filter((value) => value !== undefined && value !== ''))];
      return { name, values };
    })
    // A sample identifier is usually unique in every row and is not a useful
    // grouping candidate. Prefer semantically named columns when available;
    // only fall back to other low-cardinality columns when no such hint exists.
    .filter(({ values }) => values.length >= 2 && values.length <= 8 && values.length < table.rows.length)
    .sort((left, right) => Number(preferred.test(right.name)) - Number(preferred.test(left.name)));
  const preferredCandidates = candidates.filter(({ name }) => preferred.test(name));
  return preferredCandidates.length > 0 ? preferredCandidates : candidates;
}

function defaultContrast(values: string[], request: string): [string, string] | null {
  if (values.length !== 2) return null;
  const requested = values.find((value) => request.toLowerCase().includes(value.toLowerCase()));
  const other = values.find((value) => value !== requested);
  if (requested && other) return [requested, other];
  const treatment = values.find((value) => /treated|treatment|case|disease|ko|drug|stim/i.test(value));
  const control = values.find((value) => /control|ctrl|untreated|normal|wt|vehicle/i.test(value));
  if (treatment && control) return [treatment, control];
  return [values[0], values[1]];
}

function inputIdentity(file: { path?: string; sha256?: string; sizeBytes?: number }): string {
  return `${file.path ?? ''}|${file.sha256 ?? ''}|${file.sizeBytes ?? ''}`;
}

function designErrorMessage(error: unknown): string {
  if (error instanceof ApiStatusError) {
    try {
      const payload = JSON.parse(error.detail) as { detail?: unknown };
      if (typeof payload.detail === 'string' && payload.detail.trim()) return payload.detail;
    } catch {
      if (error.detail.trim()) return error.detail;
    }
  }
  return error instanceof Error ? error.message : '实验设计未通过校验，请检查后重试。';
}

export function ExperimentalDesignWizardModal({ isOpen, onClose }: ExperimentalDesignWizardModalProps) {
  const activeProjectId = useBiomniStore((state) => state.activeProjectId);
  const activeSessionId = useBiomniStore((state) => state.activeSessionId);
  const cloudFiles = useBiomniStore((state) => state.cloudFiles);
  const isStreaming = useBiomniStore((state) => state.isStreaming);
  const submitMessage = useBiomniStore((state) => state.submitMessage);

  const [modality, setModality] = useState<StudyModality | ''>('');
  const [studyRequest, setStudyRequest] = useState('');
  const [organism, setOrganism] = useState('');
  const [matrixFileId, setMatrixFileId] = useState('');
  const [matrixIdentity, setMatrixIdentity] = useState('');
  const [metadataFileId, setMetadataFileId] = useState('');
  const [metadataIdentity, setMetadataIdentity] = useState('');
  const [conditionCol, setConditionCol] = useState('');
  const [testLevel, setTestLevel] = useState('');
  const [referenceLevel, setReferenceLevel] = useState('');
  const [subjectCol, setSubjectCol] = useState('');
  const [covariatesText, setCovariatesText] = useState('');
  const [conditionChoices, setConditionChoices] = useState<Array<{ name: string; values: string[] }>>([]);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewNote, setPreviewNote] = useState('');
  const [error, setError] = useState<string | null>(null);

  const csvFiles = useMemo(
    () => cloudFiles.filter((file) => {
      const name = file.filename.toLowerCase();
      return name.endsWith('.csv') || file.mimeType?.toLowerCase().includes('csv');
    }),
    [cloudFiles],
  );

  const clearRoleFields = () => {
    setConditionCol('');
    setTestLevel('');
    setReferenceLevel('');
    setSubjectCol('');
    setCovariatesText('');
    setError(null);
  };

  useEffect(() => {
    if (!isOpen) return;
    const currentState = useBiomniStore.getState();
    const contractQuestion = currentState.governance?.contract?.primary_question?.trim() ?? '';
    setStudyRequest(currentState.composerDraft.trim() || (contractQuestion === 'unspecified' ? '' : contractQuestion));
    setModality('');
    setOrganism('');
    setMatrixFileId('');
    setMatrixIdentity('');
    setMetadataFileId('');
    setMetadataIdentity('');
    setConditionCol('');
    setTestLevel('');
    setReferenceLevel('');
    setSubjectCol('');
    setCovariatesText('');
    setConditionChoices([]);
    setPreviewLoading(false);
    setPreviewNote('');
    setError(null);
  }, [isOpen, activeProjectId, activeSessionId]);

  useEffect(() => {
    if (!activeSessionId || !metadataFileId) return;
    let cancelled = false;
    setPreviewLoading(true);
    setPreviewNote('正在读取元数据预览，尽量自动识别分组列…');
    void fusionClient.previewFile(activeSessionId, metadataFileId).then((rawPreview) => {
      if (cancelled) return;
      const table = previewTable(rawPreview);
      const choices = table ? likelyConditionColumns(table) : [];
      setConditionChoices(choices);
      if (choices.length === 1) {
        const selected = choices[0];
        setConditionCol(selected.name);
        const contrast = defaultContrast(selected.values, studyRequest);
        if (contrast) {
          setTestLevel(contrast[0]);
          setReferenceLevel(contrast[1]);
        }
        setPreviewNote(`已从预览识别“${selected.name}”及 ${selected.values.length} 个分组；请确认后开始。`);
      } else if (choices.length > 1) {
        setPreviewNote('检测到多个可能的分组列，请选择一个；其余字段不需要填写。');
      } else {
        setPreviewNote('暂时无法从预览确定分组，请选择分组列并填写组别。');
      }
    }).catch(() => {
      if (!cancelled) setPreviewNote('无法读取元数据预览，请手动选择分组列和组别。');
    }).finally(() => {
      if (!cancelled) setPreviewLoading(false);
    });
    return () => { cancelled = true; };
  }, [activeSessionId, metadataFileId]);

  useEffect(() => {
    const availableIds = new Set(csvFiles.map((file) => file.id));
    const selectedMatrix = csvFiles.find((file) => file.id === matrixFileId);
    const selectedMetadata = csvFiles.find((file) => file.id === metadataFileId);
    const matrixChanged = Boolean(matrixFileId && (!availableIds.has(matrixFileId) || inputIdentity(selectedMatrix ?? {}) !== matrixIdentity));
    const metadataChanged = Boolean(metadataFileId && (!availableIds.has(metadataFileId) || inputIdentity(selectedMetadata ?? {}) !== metadataIdentity));
    if (matrixChanged) {
      setMatrixFileId('');
      setMatrixIdentity('');
    }
    if (metadataChanged) {
      setMetadataFileId('');
      setMetadataIdentity('');
    }
    if (matrixChanged || metadataChanged) {
      clearRoleFields();
    }
  }, [csvFiles, matrixFileId, matrixIdentity, metadataFileId, metadataIdentity]);

  if (!isOpen) return null;

  const requiredFieldsPresent = Boolean(
    matrixFileId && metadataFileId && conditionCol.trim() && testLevel.trim() && referenceLevel.trim(),
  );

  const handleSubmit = async () => {
    const condition = conditionCol.trim();
    const test = testLevel.trim();
    const reference = referenceLevel.trim();
    const subject = subjectCol.trim();
    const covariates = uniqueColumns(covariatesText);

    if (matrixFileId === metadataFileId) {
      setError('矩阵和元数据必须选择两个不同的文件。');
      return;
    }
    if (test === reference) {
      setError('检验组和参照组必须填写两个不同的原始值。');
      return;
    }
    if (covariates.includes(condition)) {
      setError('分组列不能同时作为协变量。');
      return;
    }
    const normalizedCovariates = subject && !covariates.includes(subject)
      ? [...covariates, subject]
      : covariates;
    const designContext: StudyDesignContext = {
      modality: (modality || 'unspecified') as StudyModality,
      ...(organism.trim() ? { organism: organism.trim() } : {}),
      matrix_file_id: matrixFileId,
      metadata_file_id: metadataFileId,
      condition_col: condition,
      contrast: [test, reference],
      ...(subject ? { subject_col: subject } : {}),
      covariates: normalizedCovariates,
    };
    const prompt = studyRequest.trim() || `请使用我确认的分组设计分析所选数据：比较 ${condition} 列中的 ${test} 与 ${reference}。请先校验输入与设计，再生成可复现结果和适合该组学类型的图表；无法验证的结论请明确标注。`;

    setError(null);
    try {
      await submitMessage(prompt, designContext, onClose);
    } catch (submitError) {
      setError(designErrorMessage(submitError));
    }
  };

  return (
    <div data-testid="design-wizard-modal" className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-xs">
      <div className="flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-200 bg-slate-900 px-6 py-4 text-white">
          <div className="flex items-center gap-3">
            <FlaskConical className="h-5 w-5 text-blue-300" />
            <div>
              <h2 className="text-base font-semibold">确认分组比较设计</h2>
              <p className="text-xs text-slate-300">系统先读取数据提出候选；你只需确认不确定的分组。</p>
            </div>
          </div>
          <button type="button" aria-label="关闭" onClick={onClose} className="rounded-lg p-1.5 text-slate-300 hover:bg-white/10 hover:text-white">
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="flex-1 space-y-5 overflow-y-auto p-6 text-slate-800">
          {csvFiles.length < 2 && (
            <div role="alert" className="flex gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              请先在输入区上传矩阵 CSV 和样本元数据 CSV。此处不会重新上传或解析文件。
            </div>
          )}

          <section className="space-y-3">
            <div className="flex items-center gap-2 text-sm font-semibold"><FileSpreadsheet className="h-4 w-4 text-blue-600" />输入与类型</div>
            <label className="block text-xs font-medium text-slate-700">分析需求（可选）
              <textarea aria-label="分析需求（可选）" value={studyRequest} onChange={(event) => setStudyRequest(event.target.value)} rows={3} placeholder="例如：比较 treated 与 control，输出可复现结果和一张图" className={inputClass} />
            </label>
            <details className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2">
              <summary className="cursor-pointer text-xs font-medium text-slate-700">组学类型与物种（可选）</summary>
              <div className="mt-3 grid gap-3 sm:grid-cols-2">
                <label className="text-xs font-medium text-slate-700">组学类型
                  <select aria-label="组学类型" value={modality} onChange={(event) => setModality(event.target.value as StudyModality | '')} className={inputClass}>
                    <option value="">让系统根据数据处理</option>
                    {MODALITIES.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
                  </select>
                </label>
                <label className="text-xs font-medium text-slate-700">物种
                  <input aria-label="物种（可选）" value={organism} onChange={(event) => setOrganism(event.target.value)} placeholder="例如 Homo sapiens" className={inputClass} />
                </label>
              </div>
            </details>
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="text-xs font-medium text-slate-700">计数或特征矩阵
                <select aria-label="计数或特征矩阵" value={matrixFileId} onChange={(event) => {
                  const id = event.target.value;
                  if (matrixFileId && matrixFileId !== id) clearRoleFields();
                  setMatrixFileId(id);
                  setMatrixIdentity(inputIdentity(csvFiles.find((file) => file.id === id) ?? {}));
                }} className={inputClass}>
                  <option value="">请选择 CSV</option>
                  {csvFiles.map((file) => <option key={file.id} value={file.id}>{file.filename}</option>)}
                </select>
              </label>
              <label className="text-xs font-medium text-slate-700">样本元数据
                <select aria-label="样本元数据" value={metadataFileId} onChange={(event) => {
                  const id = event.target.value;
                  if (metadataFileId && metadataFileId !== id) clearRoleFields();
                  setMetadataFileId(id);
                  setMetadataIdentity(inputIdentity(csvFiles.find((file) => file.id === id) ?? {}));
                }} className={inputClass}>
                  <option value="">请选择 CSV</option>
                  {csvFiles.map((file) => <option key={file.id} value={file.id}>{file.filename}</option>)}
                </select>
              </label>
            </div>
            <p className="text-xs leading-relaxed text-slate-500">先选文件即可。系统会读取元数据预览，尽量自动识别分组列和组别；只有看不清时才需要你补充选择或输入。</p>
          </section>

          <section className="space-y-3 border-t border-slate-200 pt-4">
            <div className="text-sm font-semibold">分组角色</div>
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="text-xs font-medium text-slate-700 sm:col-span-2">分组列
                {conditionChoices.length > 1 ? (
                  <select aria-label="分组列名" value={conditionCol} onChange={(event) => {
                    const next = conditionChoices.find((choice) => choice.name === event.target.value);
                    setConditionCol(event.target.value);
                    const contrast = next ? defaultContrast(next.values, studyRequest) : null;
                    setTestLevel(contrast?.[0] ?? '');
                    setReferenceLevel(contrast?.[1] ?? '');
                  }} className={inputClass}>
                    <option value="">请选择一个可能的分组列</option>
                    {conditionChoices.map((choice) => <option key={choice.name} value={choice.name}>{choice.name}（{choice.values.join(' / ')}）</option>)}
                  </select>
                ) : (
                  <input aria-label="分组列名" value={conditionCol} onChange={(event) => setConditionCol(event.target.value)} placeholder="系统会优先自动识别" className={inputClass} />
                )}
              </label>
              <label className="text-xs font-medium text-slate-700">比较组
                {(conditionChoices.find((choice) => choice.name === conditionCol)?.values ?? []).length > 0 ? (
                  <select aria-label="检验组原始值" value={testLevel} onChange={(event) => setTestLevel(event.target.value)} className={inputClass}>
                    <option value="">请选择</option>
                    {(conditionChoices.find((choice) => choice.name === conditionCol)?.values ?? []).map((value) => <option key={value} value={value}>{value}</option>)}
                  </select>
                ) : (
                  <input aria-label="检验组原始值" value={testLevel} onChange={(event) => setTestLevel(event.target.value)} placeholder="例如 treated" className={inputClass} />
                )}
              </label>
              <label className="text-xs font-medium text-slate-700">参照组
                {(conditionChoices.find((choice) => choice.name === conditionCol)?.values ?? []).length > 0 ? (
                  <select aria-label="参照组原始值" value={referenceLevel} onChange={(event) => setReferenceLevel(event.target.value)} className={inputClass}>
                    <option value="">请选择</option>
                    {(conditionChoices.find((choice) => choice.name === conditionCol)?.values ?? []).map((value) => <option key={value} value={value}>{value}</option>)}
                  </select>
                ) : (
                  <input aria-label="参照组原始值" value={referenceLevel} onChange={(event) => setReferenceLevel(event.target.value)} placeholder="例如 control" className={inputClass} />
                )}
              </label>
            </div>
            {previewLoading || previewNote ? <p className="text-xs text-blue-700">{previewLoading ? '正在读取预览…' : previewNote}</p> : null}
            <details className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2">
              <summary className="cursor-pointer text-xs font-medium text-slate-700">高级设置（可选）</summary>
              <div className="mt-3 grid gap-3 sm:grid-cols-2">
                <label className="text-xs font-medium text-slate-700">个体或配对列
                  <input aria-label="个体或配对列（可选）" value={subjectCol} onChange={(event) => setSubjectCol(event.target.value)} placeholder="例如 donor_id" className={inputClass} />
                </label>
                <label className="text-xs font-medium text-slate-700">其他协变量
                  <input aria-label="其他协变量（可选）" value={covariatesText} onChange={(event) => setCovariatesText(event.target.value)} placeholder="逗号分隔，例如 batch, sex" className={inputClass} />
                </label>
              </div>
              <p className="mt-2 text-xs text-slate-500">只有配对设计或明确的批次/协变量需求才需要填写。分组列不能重复作为协变量。</p>
            </details>
          </section>

          <div className="rounded-lg border border-blue-100 bg-blue-50 p-3 text-xs leading-relaxed text-blue-900">
            不确定时可以保留“其他 / 暂未分类”；系统会先完成输入检查，再根据数据和你的回答继续，不会擅自替你决定科学对比。
          </div>
          {error && <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800">{error}</div>}
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-slate-200 bg-slate-50 px-6 py-4">
          <button type="button" onClick={onClose} className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm text-slate-700 hover:bg-slate-100">取消</button>
          <button
            type="button"
            disabled={!requiredFieldsPresent || csvFiles.length < 2 || isStreaming}
            onClick={() => void handleSubmit()}
            className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {isStreaming ? '分析进行中' : '确认并开始分析'}
          </button>
        </div>
      </div>
    </div>
  );
}
