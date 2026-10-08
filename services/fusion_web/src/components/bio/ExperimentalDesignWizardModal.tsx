import { useEffect, useMemo, useState } from 'react';
import { AlertTriangle, FileSpreadsheet, FlaskConical, X } from 'lucide-react';
import { ApiStatusError } from '../../api/fusionClient';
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
    setError(null);
  }, [isOpen, activeProjectId, activeSessionId]);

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
    modality && matrixFileId && metadataFileId && conditionCol.trim() && testLevel.trim() && referenceLevel.trim(),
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
      modality: modality as StudyModality,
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
              <p className="text-xs text-slate-300">只提交您明确填写的文件、列名和组别，不自动猜测。</p>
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
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="text-xs font-medium text-slate-700">组学类型
                <select aria-label="组学类型" value={modality} onChange={(event) => setModality(event.target.value as StudyModality | '')} className={inputClass}>
                  <option value="">请选择</option>
                  {MODALITIES.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
                </select>
              </label>
              <label className="text-xs font-medium text-slate-700">物种（可选）
                <input aria-label="物种（可选）" value={organism} onChange={(event) => setOrganism(event.target.value)} placeholder="例如 Homo sapiens" className={inputClass} />
              </label>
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
            <p className="text-xs leading-relaxed text-slate-500">矩阵第一列应为基因或特征 ID；元数据第一列应为样本 ID，且必须与矩阵样本列对应。系统会在服务端核验所选文件和列；若所选输入被替换或修改，需要重新确认。</p>
          </section>

          <section className="space-y-3 border-t border-slate-200 pt-4">
            <div className="text-sm font-semibold">分组角色</div>
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="text-xs font-medium text-slate-700 sm:col-span-2">分组列名
                <input aria-label="分组列名" value={conditionCol} onChange={(event) => setConditionCol(event.target.value)} placeholder="元数据中的精确列名" className={inputClass} />
              </label>
              <label className="text-xs font-medium text-slate-700">检验组原始值
                <input aria-label="检验组原始值" value={testLevel} onChange={(event) => setTestLevel(event.target.value)} placeholder="例如 treated" className={inputClass} />
              </label>
              <label className="text-xs font-medium text-slate-700">参照组原始值
                <input aria-label="参照组原始值" value={referenceLevel} onChange={(event) => setReferenceLevel(event.target.value)} placeholder="例如 control" className={inputClass} />
              </label>
              <label className="text-xs font-medium text-slate-700">个体或配对列（可选）
                <input aria-label="个体或配对列（可选）" value={subjectCol} onChange={(event) => setSubjectCol(event.target.value)} placeholder="例如 donor_id" className={inputClass} />
              </label>
              <label className="text-xs font-medium text-slate-700">其他协变量（可选）
                <input aria-label="其他协变量（可选）" value={covariatesText} onChange={(event) => setCovariatesText(event.target.value)} placeholder="逗号分隔，例如 batch, sex" className={inputClass} />
              </label>
            </div>
            <p className="text-xs text-slate-500">若填写个体或配对列，会将其纳入协变量。分组列不能重复作为协变量。</p>
          </section>

          <div className="rounded-lg border border-blue-100 bg-blue-50 p-3 text-xs leading-relaxed text-blue-900">
            目前确定性输入门禁仅支持 bulk RNA-seq。其他组学仍会保存您确认的设计，但门禁会显示未运行，而不会冒充已验证。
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
