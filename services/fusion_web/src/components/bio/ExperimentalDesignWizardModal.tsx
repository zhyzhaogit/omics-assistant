import React, { useState, useRef } from "react";
import {
  X,
  FlaskConical,
  Sparkles,
  CheckCircle2,
  AlertTriangle,
  Users,
  Settings2,
  FileSpreadsheet,
  ArrowRight,
  ShieldCheck,
  HelpCircle,
  Plus,
  Trash2,
  UploadCloud,
} from "lucide-react";
import { useBiomniStore } from "../../store/useBiomniStore";
import { parseSampleMatrixContent } from "../../utils/matrixParser";

export interface SampleMetadataItem {
  sampleId: string;
  donor: string;
  condition: "control" | "treated";
  cellType?: string;
}

interface ExperimentalDesignWizardModalProps {
  isOpen: boolean;
  onClose: () => void;
}

const DEFAULT_AIRWAY_SAMPLES: SampleMetadataItem[] = [
  { sampleId: "SRR1039508", donor: "N61311", condition: "control", cellType: "Airway Smooth Muscle" },
  { sampleId: "SRR1039509", donor: "N61311", condition: "treated", cellType: "Airway Smooth Muscle" },
  { sampleId: "SRR1039512", donor: "N052611", condition: "control", cellType: "Airway Smooth Muscle" },
  { sampleId: "SRR1039513", donor: "N052611", condition: "treated", cellType: "Airway Smooth Muscle" },
  { sampleId: "SRR1039516", donor: "N080611", condition: "control", cellType: "Airway Smooth Muscle" },
  { sampleId: "SRR1039517", donor: "N080611", condition: "treated", cellType: "Airway Smooth Muscle" },
  { sampleId: "SRR1039520", donor: "N061011", condition: "control", cellType: "Airway Smooth Muscle" },
  { sampleId: "SRR1039521", donor: "N061011", condition: "treated", cellType: "Airway Smooth Muscle" },
];

export function ExperimentalDesignWizardModal({
  isOpen,
  onClose,
}: ExperimentalDesignWizardModalProps) {
  const [datasetSource, setDatasetSource] = useState<"preset_airway" | "custom">("preset_airway");
  const [samples, setSamples] = useState<SampleMetadataItem[]>(DEFAULT_AIRWAY_SAMPLES);
  const [isPaired, setIsPaired] = useState<boolean>(true);
  const [fdrCutoff, setFdrCutoff] = useState<number>(0.05);
  const [fcCutoff, setFcCutoff] = useState<number>(1.0);
  const [dualEngineConsensus, setDualEngineConsensus] = useState<boolean>(true);
  const [studyQuestion, setStudyQuestion] = useState<string>(
    "评估地塞米松（Dexamethasone）处理对人类气道平滑肌细胞（ASM）的转录组调控效应与关键抗炎靶点（GSE52778）"
  );

  const [newSampleId, setNewSampleId] = useState<string>("");
  const [newDonor, setNewDonor] = useState<string>("");
  const [newCondition, setNewCondition] = useState<"control" | "treated">("control");

  const [uploadedFileName, setUploadedFileName] = useState<string | null>(null);
  const [parseError, setParseError] = useState<string | null>(null);
  const [isUploading, setIsUploading] = useState<boolean>(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const submitMessage = useBiomniStore((state) => state.submitMessage);
  const setComposerDraft = useBiomniStore((state) => state.setComposerDraft);
  const uploadCloudFiles = useBiomniStore((state) => state.uploadCloudFiles);

  if (!isOpen) return null;

  const controlSamples = samples.filter((s) => s.condition === "control");
  const treatedSamples = samples.filter((s) => s.condition === "treated");
  const uniqueDonors = Array.from(new Set(samples.map((s) => s.donor).filter(Boolean)));

  const handleToggleCondition = (sampleId: string) => {
    setSamples((prev) =>
      prev.map((s) =>
        s.sampleId === sampleId
          ? { ...s, condition: s.condition === "control" ? "treated" : "control" }
          : s
      )
    );
  };

  const handleAddCustomSample = () => {
    if (!newSampleId.trim()) return;
    setSamples((prev) => [
      ...prev,
      {
        sampleId: newSampleId.trim(),
        donor: newDonor.trim() || `Donor_${prev.length + 1}`,
        condition: newCondition,
      },
    ]);
    setNewSampleId("");
    setNewDonor("");
  };

  const handleDeleteSample = (sampleId: string) => {
    setSamples((prev) => prev.filter((s) => s.sampleId !== sampleId));
  };

  const handleFileUpload = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;
    setIsUploading(true);
    setParseError(null);
    try {
      const text = await file.text();
      const parsed = parseSampleMatrixContent(text);
      if (!parsed.success || parsed.samples.length === 0) {
        setParseError(parsed.error || "未能识别出有效的样本列，请检查文件格式");
        setIsUploading(false);
        return;
      }
      setSamples(parsed.samples);
      setDatasetSource("custom");
      setUploadedFileName(file.name);
      setStudyQuestion(`针对上传的数据矩阵（${file.name}），开展严格的双引擎差异表达分析`);
      // Also upload the file to workspace cloud
      await uploadCloudFiles([file]);
    } catch (err) {
      setParseError(err instanceof Error ? err.message : "文件解析失败");
    } finally {
      setIsUploading(false);
      if (event.target) event.target.value = "";
    }
  };

  const handleResetToAirway = () => {
    setDatasetSource("preset_airway");
    setSamples(DEFAULT_AIRWAY_SAMPLES);
    setIsPaired(true);
    setUploadedFileName(null);
    setParseError(null);
    setStudyQuestion(
      "评估地塞米松（Dexamethasone）处理对人类气道平滑肌细胞（ASM）的转录组调控效应与关键抗炎靶点（GSE52778）"
    );
  };

  const handleApplyAndExecute = async () => {
    const formula = isPaired ? "~ donor + condition（自身配对设计）" : "~ condition（两组非配对设计）";
    const controlList = controlSamples.map((s) => `${s.sampleId}${s.donor ? `(${s.donor})` : ""}`).join(", ");
    const treatedList = treatedSamples.map((s) => `${s.sampleId}${s.donor ? `(${s.donor})` : ""}`).join(", ");
    const fileNotice = datasetSource === "custom" && uploadedFileName
      ? `- 数据源文件：已上传至云端工作区矩阵文件 [${uploadedFileName}]（请从该矩阵提取表达值）\n`
      : "";

    const prompt = `请基于已核验确认的科研实验设计与样本分组，启动严格的双引擎差异表达分析（PyDESeq2 与 edgeR）：
${fileNotice}- 主要研究问题：${studyQuestion}
- 实验设计模型：${formula}
- 对照组 (Control)：${controlList}
- 实验组 (Treated)：${treatedList}
- 统计门禁标准：FDR < ${fdrCutoff}, |log2FC| ≥ ${fcCutoff}
- 仲裁规则：${dualEngineConsensus ? "开启 PyDESeq2 与 edgeR 双引擎独立共识，仅保留交集显著 DEG" : "单引擎基准"}
请执行分析，生成质控与科研契约、火山图/差异基因表，并深入解读关键靶点的分子机制及下游验证实验方案。`;

    onClose();
    await submitMessage(prompt);
  };

  const handleFillDraftOnly = () => {
    const formula = isPaired ? "~ donor + condition（自身配对设计）" : "~ condition（两组非配对设计）";
    const controlList = controlSamples.map((s) => `${s.sampleId}${s.donor ? `(${s.donor})` : ""}`).join(", ");
    const treatedList = treatedSamples.map((s) => `${s.sampleId}${s.donor ? `(${s.donor})` : ""}`).join(", ");
    const fileNotice = datasetSource === "custom" && uploadedFileName
      ? `- 数据源文件：已上传至云端工作区矩阵文件 [${uploadedFileName}]\n`
      : "";

    const prompt = `请基于以下实验设计开展双引擎差异表达分析：
${fileNotice}- 研究问题：${studyQuestion}
- 设计公式：${formula}
- 对照组：${controlList}
- 处理组：${treatedList}
- 统计阈值：FDR < ${fdrCutoff}, |log2FC| ≥ ${fcCutoff}`;

    setComposerDraft(prompt);
    onClose();
  };

  return (
    <div
      data-testid="design-wizard-modal"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-xs animate-fadeIn"
    >
      <div className="flex h-[90vh] max-h-[820px] w-full max-w-4xl flex-col rounded-2xl bg-white shadow-2xl border border-slate-200 overflow-hidden">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-slate-200 bg-gradient-to-r from-slate-900 via-blue-950 to-indigo-950 px-6 py-4 text-white">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-blue-500/20 text-blue-400 border border-blue-400/30">
              <FlaskConical className="h-5 w-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-base font-bold tracking-tight">实验设计与样本分组向导</h2>
                <span className="rounded bg-blue-500/20 px-2 py-0.5 text-[11px] font-medium text-blue-300 border border-blue-400/30">
                  Experimental Design Wizard
                </span>
              </div>
              <p className="text-xs text-slate-300">
                标准化定义样本对照/处理条件、供体配对协变量与统计门禁规则
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-white/10 hover:text-white transition"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Modal Body */}
        <div className="flex-1 overflow-y-auto p-6 space-y-6 text-slate-800">
          {/* Section 1: Dataset Source Selection */}
          <div>
            <label className="text-xs font-bold uppercase tracking-wider text-slate-500 mb-2 flex items-center gap-1.5">
              <FileSpreadsheet className="h-4 w-4 text-blue-600" />
              <span>第一步：选择实验数据集</span>
            </label>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3 mt-1.5">
              <div
                data-testid="wizard-preset-dataset-card"
                onClick={handleResetToAirway}
                className={`cursor-pointer rounded-xl border p-3.5 transition ${
                  datasetSource === "preset_airway"
                    ? "border-blue-600 bg-blue-50/60 ring-1 ring-blue-500"
                    : "border-slate-200 hover:border-slate-300 bg-slate-50/50"
                }`}
              >
                <div className="flex items-start justify-between">
                  <div className="font-semibold text-sm text-slate-900 flex items-center gap-1.5">
                    <span>经典气道平滑肌配对转录组</span>
                    <span className="rounded bg-blue-100 px-1.5 py-0.2 text-[10px] font-bold text-blue-800">
                      GSE52778
                    </span>
                  </div>
                  {datasetSource === "preset_airway" && (
                    <CheckCircle2 className="h-4 w-4 text-blue-600" />
                  )}
                </div>
                <p className="mt-1 text-xs text-slate-600 leading-relaxed">
                  4 位健康/哮喘供体自身的配对测序数据（8 样本），评估地塞米松抗炎反应。预载表达矩阵与元数据。
                </p>
              </div>

              <div
                data-testid="wizard-custom-dataset-card"
                onClick={() => setDatasetSource("custom")}
                className={`cursor-pointer rounded-xl border p-3.5 transition ${
                  datasetSource === "custom"
                    ? "border-blue-600 bg-blue-50/60 ring-1 ring-blue-500"
                    : "border-slate-200 hover:border-slate-300 bg-slate-50/50"
                }`}
              >
                <div className="flex items-start justify-between">
                  <div className="font-semibold text-sm text-slate-900 flex items-center gap-1.5">
                    <span>自定义实验样本矩阵</span>
                    <span className="rounded bg-amber-100 px-1.5 py-0.2 text-[10px] font-bold text-amber-800">
                      自定义 / 上传
                    </span>
                  </div>
                  {datasetSource === "custom" && (
                    <CheckCircle2 className="h-4 w-4 text-blue-600" />
                  )}
                </div>
                <p className="mt-1 text-xs text-slate-600 leading-relaxed">
                  使用您上传的表达矩阵 CSV/TSV，系统将自动识别表头样本并推断分组，支持自由微调。
                </p>
              </div>
            </div>

            {/* Custom File Upload & Parsing Panel */}
            {datasetSource === "custom" && (
              <div className="mt-3 rounded-xl border border-blue-200 bg-blue-50/50 p-3.5 space-y-2.5 animate-fadeIn">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-blue-600/10 text-blue-600">
                      <UploadCloud className="h-4 w-4" />
                    </div>
                    <div>
                      <div className="text-xs font-semibold text-slate-900">
                        上传表达矩阵或样本元数据表
                      </div>
                      <div className="text-[11px] text-slate-500">
                        支持 Counts 表达矩阵（自动提取列名作为样本）或样本清单（自动映射分组与供体）
                      </div>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <input
                      ref={fileInputRef}
                      type="file"
                      accept=".csv,.tsv,.txt"
                      onChange={handleFileUpload}
                      className="hidden"
                      data-testid="wizard-matrix-file-input"
                    />
                    <button
                      type="button"
                      disabled={isUploading}
                      onClick={() => fileInputRef.current?.click()}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-medium text-white shadow-xs hover:bg-blue-700 disabled:opacity-50 transition cursor-pointer"
                    >
                      <UploadCloud className="h-3.5 w-3.5" />
                      <span>{isUploading ? "正在解析并上传..." : "上传并自动解析矩阵"}</span>
                    </button>
                  </div>
                </div>

                {uploadedFileName && (
                  <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
                    <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
                    <span>
                      已成功解析并挂载矩阵文件：<strong>{uploadedFileName}</strong>（识别出 {samples.length} 例样本，已就绪）
                    </span>
                  </div>
                )}

                {parseError && (
                  <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
                    <AlertTriangle className="h-4 w-4 shrink-0 text-rose-600" />
                    <span>{parseError}</span>
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Section 2: Sample Cohort Configuration */}
          <div>
            <div className="flex items-center justify-between mb-2">
              <label className="text-xs font-bold uppercase tracking-wider text-slate-500 flex items-center gap-1.5">
                <Users className="h-4 w-4 text-indigo-600" />
                <span>第二步：样本分组与供体配对映射 ({samples.length} 样本)</span>
              </label>
              <div className="flex items-center gap-2 text-xs">
                <span className="rounded-full bg-slate-100 px-2.5 py-0.5 font-medium text-slate-700">
                  对照组: {controlSamples.length}
                </span>
                <span className="rounded-full bg-indigo-50 px-2.5 py-0.5 font-medium text-indigo-700 border border-indigo-200">
                  实验处理组: {treatedSamples.length}
                </span>
                <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 font-medium text-emerald-700 border border-emerald-200">
                  供体数: {uniqueDonors.length}
                </span>
              </div>
            </div>

            {/* Validation Banner */}
            {controlSamples.length < 2 || treatedSamples.length < 2 ? (
              <div className="mb-3 flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 p-2.5 text-xs text-amber-800">
                <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600" />
                <span>
                  <strong>生物学重复提示：</strong>统计模型（DESeq2 / edgeR）要求每个条件组至少包含 2 例生物学重复，以准确估计负二项离散度（Dispersion）。
                </span>
              </div>
            ) : (
              <div className="mb-3 flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50/70 p-2.5 text-xs text-emerald-800">
                <ShieldCheck className="h-4 w-4 shrink-0 text-emerald-600" />
                <span>
                  <strong>分组校验通过：</strong>对照组与处理组均满足样本重复门禁要求（≥2 重复），符合高置信度统计推断标准。
                </span>
              </div>
            )}

            {/* Sample Table */}
            <div className="max-h-56 overflow-y-auto rounded-xl border border-slate-200 bg-white">
              <table className="w-full border-collapse text-left text-xs">
                <thead className="sticky top-0 border-b border-slate-200 bg-slate-50 font-semibold text-slate-700">
                  <tr>
                    <th className="px-3 py-2">样本 ID (Sample ID)</th>
                    <th className="px-3 py-2">配对供体 / 批次 (Donor/Batch)</th>
                    <th className="px-3 py-2">实验分组 (Condition)</th>
                    <th className="px-3 py-2 text-right">切换分组</th>
                    {datasetSource === "custom" && <th className="px-3 py-2 text-right">操作</th>}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 font-mono">
                  {samples.map((s) => (
                    <tr key={s.sampleId} className="hover:bg-slate-50/80 transition">
                      <td className="px-3 py-2 font-bold text-slate-900">{s.sampleId}</td>
                      <td className="px-3 py-2 text-slate-600">
                        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium text-slate-700">
                          {s.donor || "未指定"}
                        </span>
                      </td>
                      <td className="px-3 py-2">
                        <span
                          className={`inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                            s.condition === "control"
                              ? "bg-slate-100 text-slate-700 border border-slate-200"
                              : "bg-indigo-100 text-indigo-800 border border-indigo-200"
                          }`}
                        >
                          {s.condition === "control" ? "对照组 (Control)" : "处理组 (Treated)"}
                        </span>
                      </td>
                      <td className="px-3 py-2 text-right font-sans">
                        <button
                          type="button"
                          onClick={() => handleToggleCondition(s.sampleId)}
                          className="rounded border border-slate-200 bg-white px-2 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-100 transition shadow-2xs"
                        >
                          设为 {s.condition === "control" ? "处理组" : "对照组"}
                        </button>
                      </td>
                      {datasetSource === "custom" && (
                        <td className="px-3 py-2 text-right font-sans">
                          <button
                            type="button"
                            onClick={() => handleDeleteSample(s.sampleId)}
                            className="text-rose-600 hover:text-rose-800 p-1"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* Add Custom Sample Row (if custom) */}
            {datasetSource === "custom" && (
              <div className="mt-2.5 flex flex-wrap items-center gap-2 rounded-lg border border-dashed border-slate-300 bg-slate-50/80 p-2.5 text-xs">
                <input
                  type="text"
                  placeholder="样本编号 (如 GSM12345)"
                  value={newSampleId}
                  onChange={(e) => setNewSampleId(e.target.value)}
                  className="rounded border border-slate-300 bg-white px-2 py-1 text-xs font-mono"
                />
                <input
                  type="text"
                  placeholder="供体/个体 (如 Donor1)"
                  value={newDonor}
                  onChange={(e) => setNewDonor(e.target.value)}
                  className="rounded border border-slate-300 bg-white px-2 py-1 text-xs font-mono"
                />
                <select
                  value={newCondition}
                  onChange={(e) => setNewCondition(e.target.value as any)}
                  className="rounded border border-slate-300 bg-white px-2 py-1 text-xs"
                >
                  <option value="control">对照组 (Control)</option>
                  <option value="treated">处理组 (Treated)</option>
                </select>
                <button
                  type="button"
                  onClick={handleAddCustomSample}
                  className="inline-flex items-center gap-1 rounded bg-slate-900 px-2.5 py-1 text-xs font-medium text-white hover:bg-slate-800 transition"
                >
                  <Plus className="h-3 w-3" />
                  <span>添加样本</span>
                </button>
              </div>
            )}
          </div>

          {/* Section 3: Statistical Model & Cutoffs */}
          <div>
            <label className="text-xs font-bold uppercase tracking-wider text-slate-500 mb-2 flex items-center gap-1.5">
              <Settings2 className="h-4 w-4 text-purple-600" />
              <span>第三步：统计模型与质量门禁参数</span>
            </label>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4 mt-1.5">
              {/* Formula & Pairing */}
              <div className="rounded-xl border border-slate-200 bg-slate-50/60 p-3.5 space-y-2.5">
                <div className="font-semibold text-xs text-slate-900">实验设计模型公式 (Design Formula)</div>
                <div className="space-y-1.5">
                  <label className="flex items-center gap-2 cursor-pointer text-xs">
                    <input
                      type="radio"
                      name="design_formula"
                      checked={isPaired}
                      onChange={() => setIsPaired(true)}
                      className="text-blue-600"
                    />
                    <span className="font-medium text-slate-800">配对设计：~ donor + condition</span>
                    <span className="rounded bg-blue-100 px-1.5 py-0.2 text-[10px] font-bold text-blue-700">
                      推荐
                    </span>
                  </label>
                  <p className="text-[11px] text-slate-500 pl-5 leading-tight">
                    校正供体个体间基线表达差异，大幅降低假阴性率并提高统计检出效能。
                  </p>

                  <label className="flex items-center gap-2 cursor-pointer text-xs pt-1">
                    <input
                      type="radio"
                      name="design_formula"
                      checked={!isPaired}
                      onChange={() => setIsPaired(false)}
                      className="text-blue-600"
                    />
                    <span className="font-medium text-slate-800">非配对独立双组：~ condition</span>
                  </label>
                </div>
              </div>

              {/* Thresholds & Consensus */}
              <div className="rounded-xl border border-slate-200 bg-slate-50/60 p-3.5 space-y-2.5">
                <div className="font-semibold text-xs text-slate-900">统计门禁过滤阈值 (Significance Cutoffs)</div>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <span className="text-[11px] text-slate-600 block mb-1">FDR 截断阈值:</span>
                    <select
                      value={fdrCutoff}
                      onChange={(e) => setFdrCutoff(Number(e.target.value))}
                      className="w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs font-mono"
                    >
                      <option value={0.01}>0.01 (严苛)</option>
                      <option value={0.05}>0.05 (标准推荐)</option>
                      <option value={0.10}>0.10 (宽松探索)</option>
                    </select>
                  </div>
                  <div>
                    <span className="text-[11px] text-slate-600 block mb-1">|log₂FC| 截断阈值:</span>
                    <select
                      value={fcCutoff}
                      onChange={(e) => setFcCutoff(Number(e.target.value))}
                      className="w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs font-mono"
                    >
                      <option value={0.585}>0.585 (1.5 倍)</option>
                      <option value={1.0}>1.0 (2.0 倍推荐)</option>
                      <option value={1.5}>1.5 (2.8 倍)</option>
                      <option value={2.0}>2.0 (4.0 倍)</option>
                    </select>
                  </div>
                </div>

                <label className="flex items-center gap-2 cursor-pointer text-xs pt-1">
                  <input
                    type="checkbox"
                    checked={dualEngineConsensus}
                    onChange={(e) => setDualEngineConsensus(e.target.checked)}
                    className="rounded text-blue-600"
                  />
                  <span className="font-medium text-slate-800">
                    开启 PyDESeq2 与 edgeR 双引擎独立共识仲裁
                  </span>
                </label>
              </div>
            </div>
          </div>

          {/* Section 4: Primary Scientific Question */}
          <div>
            <label className="text-xs font-bold uppercase tracking-wider text-slate-500 mb-1.5 flex items-center gap-1.5">
              <Sparkles className="h-4 w-4 text-amber-500" />
              <span>第四步：拟解决的科学问题与实验目标</span>
            </label>
            <textarea
              rows={2}
              value={studyQuestion}
              onChange={(e) => setStudyQuestion(e.target.value)}
              placeholder="请输入本次实验的核心研究问题..."
              className="w-full rounded-xl border border-slate-300 bg-white p-3 text-xs leading-relaxed text-slate-800 focus:border-blue-500 focus:outline-none"
            />
          </div>
        </div>

        {/* Footer */}
        <div className="flex items-center justify-between border-t border-slate-200 bg-slate-50/90 px-6 py-3.5">
          <div className="text-xs text-slate-500">
            设计契约将自动注入本次会话并驱动分析引擎
          </div>
          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={handleFillDraftOnly}
              className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 transition shadow-2xs"
            >
              仅填入输入框草稿
            </button>
            <button
              type="button"
              disabled={controlSamples.length === 0 || treatedSamples.length === 0}
              onClick={handleApplyAndExecute}
              className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-4 py-1.5 text-xs font-medium text-white shadow-sm hover:bg-blue-700 disabled:opacity-50 transition"
            >
              <Sparkles className="h-3.5 w-3.5" />
              <span>启动双引擎科学分析</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
