import { type ChangeEvent, type FormEvent, type KeyboardEvent, useEffect, useRef, useState } from "react";
import { Paperclip, Send, Square, Sparkles, FlaskConical } from "lucide-react";
import { Button } from "../ui/button";
import { useBiomniStore } from "../../store/useBiomniStore";
import { useI18n } from "../../i18n";
import { ExperimentalDesignWizardModal } from "../bio/ExperimentalDesignWizardModal";

const ACTION_CHIPS = [
  {
    icon: "🧬",
    label: "GO/KEGG 功能通路富集",
    prompt:
      "请针对当前差异表达分析中显著失调的基因集，运行深入的 GO 生物学过程（Biological Process）与 KEGG 信号通路富集分析，找出关键失调通路及包含的靶点基因。",
  },
  {
    icon: "🎯",
    label: "哮喘/抗炎核心靶点网络",
    prompt:
      "请结合当前数据与权威文献，系统梳理下调最显著的细胞外基质胶原基因（如 COL1A1）与上调最显著的抗炎靶点（如 CRISPLD2、DUSP1）在气道平滑肌细胞中的协同拮抗网络。",
  },
  {
    icon: "🔬",
    label: "拟定 qPCR / WB 实验验证方案",
    prompt:
      "请根据当前差异表达结果，为关键靶点（CRISPLD2、COL1A1、DUSP1）设计一套严密的体外细胞生物学实验验证方案（包括转录水平 qPCR 引物设计、刺激时间/浓度梯度、内参选择与 Western Blot 蛋白检测）。",
  },
  {
    icon: "📑",
    label: "生成多组学科研学术简报",
    prompt:
      "请汇总本次转录组配对差异表达分析、质控门禁指标与功能通路富集结果，生成一份结构化科研学术简报，包含研究结论、关键证据链与后续转化建议。",
  },
];

export function InputConsole() {
  const { t } = useI18n();
  const historyBrowsingRef = useRef(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const draft = useBiomniStore((state) => state.composerDraft);
  const pendingAttachments = useBiomniStore((state) => state.pendingMessageFiles);
  const setDraft = useBiomniStore((state) => state.setComposerDraft);
  const submitMessage = useBiomniStore((state) => state.submitMessage);
  const stopStreaming = useBiomniStore((state) => state.stopStreaming);
  const uploadCloudFiles = useBiomniStore((state) => state.uploadCloudFiles);
  const recallPreviousComposerHistory = useBiomniStore(
    (state) => state.recallPreviousComposerHistory,
  );
  const recallNextComposerHistory = useBiomniStore(
    (state) => state.recallNextComposerHistory,
  );
  const composerHistory = useBiomniStore((state) => state.composerHistory);
  const isBrowsingComposerHistory = useBiomniStore(
    (state) => state.composerHistoryCursor !== null,
  );
  const isStreaming = useBiomniStore((state) => state.isStreaming);
  const messages = useBiomniStore((state) => state.messages);
  const [isWizardOpen, setIsWizardOpen] = useState(false);

  function handleActionChipClick(prompt: string) {
    historyBrowsingRef.current = false;
    setDraft(prompt);
    textareaRef.current?.focus();
  }

  useEffect(() => {
    const textarea = textareaRef.current;
    if (!textarea) return;
    textarea.style.height = "auto";
    const nextHeight = Math.min(Math.max(textarea.scrollHeight, 44), 180);
    textarea.style.height = `${nextHeight}px`;
  }, [draft]);

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isStreaming) {
      void stopStreaming();
      return;
    }
    void submitMessage(draft);
  }

  function handleAttachmentChange(event: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.target.files ?? []);
    if (files.length > 0) void uploadCloudFiles(files);
    event.target.value = "";
  }

  function handleComposerKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Escape" && isStreaming) {
      event.preventDefault();
      void stopStreaming();
      return;
    }
    if (
      event.key === "Enter" &&
      (event.ctrlKey || event.metaKey || event.shiftKey)
    ) {
      event.preventDefault();
      const target = event.currentTarget;
      const selectionStart = target.selectionStart;
      const selectionEnd = target.selectionEnd;
      const nextDraft = `${target.value.slice(0, selectionStart)}\n${target.value.slice(selectionEnd)}`;
      const nextCursor = selectionStart + 1;
      historyBrowsingRef.current = false;
      setDraft(nextDraft);
      window.requestAnimationFrame(() => target.setSelectionRange(nextCursor, nextCursor));
      return;
    }
    if (
      event.key === "Enter" &&
      !event.ctrlKey &&
      !event.metaKey &&
      !event.shiftKey
    ) {
      event.preventDefault();
      if (isStreaming) return;
      void submitMessage(draft);
      return;
    }
    if (
      event.key === "ArrowUp" &&
      (isBrowsingComposerHistory ||
        historyBrowsingRef.current ||
        composerHistory.includes(event.currentTarget.value) ||
        (event.currentTarget.selectionStart === 0 &&
          event.currentTarget.selectionEnd === 0 &&
          !event.currentTarget.value.includes("\n")))
    ) {
      event.preventDefault();
      historyBrowsingRef.current = true;
      recallPreviousComposerHistory();
      return;
    }
    if (
      event.key === "ArrowDown" &&
      (isBrowsingComposerHistory ||
        historyBrowsingRef.current ||
        composerHistory.includes(event.currentTarget.value) ||
        (event.currentTarget.selectionStart === event.currentTarget.value.length &&
          event.currentTarget.selectionEnd === event.currentTarget.value.length &&
          !event.currentTarget.value.includes("\n")))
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

  return (
    <form
      className="border-t border-slate-200 bg-white px-5 py-3"
      onSubmit={handleSubmit}
    >
      {/* Quick Start Onboarding Chips for empty session */}
      {messages.length === 0 && !isStreaming && (
        <div className="mb-2.5 flex flex-wrap items-center gap-2 text-[12px]">
          <span className="text-slate-500 font-medium flex items-center gap-1 shrink-0 select-none text-xs">
            <Sparkles className="h-3.5 w-3.5 text-blue-600" />
            快速开启研究:
          </span>
          <button
            type="button"
            onClick={() => setIsWizardOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-full border border-blue-200 bg-blue-50/90 px-3 py-1 text-blue-700 hover:bg-blue-100 hover:border-blue-300 font-medium transition cursor-pointer shadow-2xs active:scale-95"
          >
            <FlaskConical className="h-3.5 w-3.5 text-blue-600" />
            <span>🧪 实验设计与样本分组向导</span>
          </button>
          <button
            type="button"
            onClick={() =>
              handleActionChipClick(
                "请基于 GSE52778 经典人类气道平滑肌细胞（ASM）转录组测序数据，执行地塞米松（Dex）处理 vs 未处理对照（Untreated）的双引擎配对差异表达分析（PyDESeq2 与 edgeR），消除 4 位供体的个体背景异质性，并给出核心失调靶点。"
              )
            }
            className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-slate-700 hover:bg-slate-100 hover:text-slate-900 transition cursor-pointer shadow-2xs active:scale-95"
          >
            <span>🧬 加载经典气道转录组分析 (GSE52778)</span>
          </button>
        </div>
      )}

      {/* Research Next Action Chips */}
      {messages.length > 0 && !isStreaming && (
        <div className="mb-2.5 flex flex-wrap items-center gap-1.5 overflow-x-auto text-[11.5px]">
          <span className="text-slate-400 text-[11px] mr-0.5 flex items-center gap-1 shrink-0 font-medium select-none">
            <Sparkles className="h-3.5 w-3.5 text-amber-500" />
            推荐下一步:
          </span>
          <button
            type="button"
            onClick={() => setIsWizardOpen(true)}
            className="inline-flex shrink-0 items-center gap-1 rounded-full border border-blue-200 bg-blue-50/90 px-2.5 py-1 text-blue-700 hover:border-blue-300 hover:bg-blue-100 transition cursor-pointer shadow-2xs active:scale-95"
            title="查看或调整实验样本分组与统计设计"
          >
            <FlaskConical className="h-3 w-3 text-blue-600" />
            <span className="font-medium">实验分组向导</span>
          </button>
          {ACTION_CHIPS.map((chip) => (
            <button
              key={chip.label}
              type="button"
              onClick={() => handleActionChipClick(chip.prompt)}
              className="inline-flex shrink-0 items-center gap-1 rounded-full border border-slate-200 bg-slate-50/90 px-2.5 py-1 text-slate-700 hover:border-blue-300 hover:bg-blue-50 hover:text-blue-700 transition cursor-pointer shadow-2xs active:scale-95"
            >
              <span>{chip.icon}</span>
              <span className="font-medium">{chip.label}</span>
            </button>
          ))}
        </div>
      )}

      <div className="relative flex flex-col rounded-xl border border-slate-200 bg-white shadow-xs focus-within:border-slate-400 focus-within:ring-1 focus-within:ring-slate-400 transition">
        <input
          ref={fileInputRef}
          type="file"
          multiple
          hidden
          onChange={handleAttachmentChange}
          aria-label={t("uploadMessageAttachmentsAria")}
        />
        {pendingAttachments.length > 0 ? (
          <div className="flex flex-wrap items-center gap-2 p-3 pb-0 text-[12px] text-slate-600">
            <span className="font-medium text-slate-700">{t("pendingAttachments")}</span>
            {pendingAttachments.map((attachment) => (
              <span
                key={attachment}
                className="max-w-[220px] truncate rounded border border-slate-200 bg-slate-50 px-2 py-1 font-mono text-[11px] text-slate-600"
                title={attachment}
              >
                {attachment}
              </span>
            ))}
          </div>
        ) : null}
        <textarea
          ref={textareaRef}
          aria-label={t("inputAria")}
          value={draft}
          onChange={(event) => {
            historyBrowsingRef.current = false;
            setDraft(event.target.value);
          }}
          onKeyDown={handleComposerKeyDown}
          placeholder={t("inputPlaceholder")}
          rows={1}
          className="w-full resize-none border-0 bg-transparent px-3.5 pt-3 pb-2 font-sans text-[14px] leading-relaxed text-slate-900 outline-none placeholder:text-slate-400 focus:ring-0 focus:outline-none"
          style={{ minHeight: "44px", maxHeight: "180px" }}
        />
        <div className="flex items-center justify-between border-t border-slate-100/90 px-2.5 py-1.5">
          <div className="flex items-center gap-1.5">
            <Button
              type="button"
              aria-label={t("attachFileAria")}
              className="h-8 w-8 px-0 text-slate-500 hover:text-slate-800 hover:bg-slate-100 rounded-md border-0 shadow-none bg-transparent"
              onClick={() => fileInputRef.current?.click()}
              title="上传表达矩阵或样本元数据"
            >
              <Paperclip className="h-4 w-4" />
            </Button>
            <Button
              type="button"
              aria-label="打开实验设计向导"
              className="h-8 w-8 px-0 text-slate-500 hover:text-blue-600 hover:bg-blue-50 rounded-md border-0 shadow-none bg-transparent"
              onClick={() => setIsWizardOpen(true)}
              title="实验设计与样本分组向导 (Design Wizard)"
            >
              <FlaskConical className="h-4 w-4" />
            </Button>
          </div>
          {isStreaming ? (
            <Button
              type="button"
              aria-label={t("cancelCurrentRunAria")}
              className="h-8 rounded-lg !border-rose-600 !bg-rose-600 px-3.5 text-xs !text-white hover:!bg-rose-700 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-rose-500 shadow-xs transition-colors"
              onClick={() => void stopStreaming()}
            >
              <Square className="h-3 w-3 fill-current" />
              <span className="ml-1.5 font-medium">{t("stop")}</span>
            </Button>
          ) : (
            <Button
              type="submit"
              className="h-8 rounded-lg !border-slate-900 !bg-slate-900 px-3.5 text-xs !text-white hover:!bg-slate-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-500"
            >
              <Send className="h-3.5 w-3.5" />
              <span className="ml-1">{t("send")}</span>
            </Button>
          )}
        </div>
      </div>

      <ExperimentalDesignWizardModal
        isOpen={isWizardOpen}
        onClose={() => setIsWizardOpen(false)}
      />
    </form>
  );
}
