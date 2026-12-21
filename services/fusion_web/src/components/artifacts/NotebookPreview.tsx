import { useMemo } from "react";
import { AlertTriangle, BookOpen, Code2, FileText, Terminal } from "lucide-react";
import { MarkdownRenderer } from "../markdown/MarkdownRenderer";
import { useI18n } from "../../i18n";
import { formatLanguageBadge, highlightCode } from "../../utils/codeHighlight";
import { wrapSandboxedHtmlDoc } from "../../utils/sandboxHtml";
import {
  normalizeNotebookCell,
  normalizeNotebookOutput,
  parseNotebookPreview,
  type NotebookCellPreview,
  type NotebookOutputPreview,
  type NotebookPreviewData,
} from "../../store/storeHelpers";

export {
  normalizeNotebookCell,
  normalizeNotebookOutput,
  parseNotebookPreview,
  type NotebookCellPreview,
  type NotebookOutputPreview,
  type NotebookPreviewData,
};

function NotebookCodeCell({
  cell,
  language,
  index,
}: {
  cell: NotebookCellPreview;
  language?: string | null;
  index: number;
}) {
  const highlighted = useMemo(
    () => highlightCode(cell.source, language ?? "python"),
    [cell.source, language],
  );
  const badge = formatLanguageBadge(highlighted.language ?? language ?? "python");
  const execLabel = cell.executionCount !== null && cell.executionCount !== undefined
    ? `In [${cell.executionCount}]:`
    : "In [ ]:";

  return (
    <div
      data-testid="notebook-code-cell"
      data-cell-index={index}
      className="overflow-hidden rounded-xl border border-[#E6E4DD] bg-white shadow-2xs"
    >
      <div className="flex items-center justify-between border-b border-[#E6E4DD] bg-[#FAF9F6] px-3 py-1.5 text-[11px]">
        <div className="flex items-center gap-2 font-mono text-slate-600">
          <Code2 className="h-3.5 w-3.5 text-emerald-700" />
          <span data-testid="notebook-exec-count" className="font-semibold text-teal-800">
            {execLabel}
          </span>
        </div>
        <span className="rounded bg-[#EFECE5] px-1.5 py-0.5 font-mono text-[10px] font-medium uppercase text-slate-600">
          {badge}
        </span>
      </div>

      <div className="overflow-x-auto bg-white py-2 font-mono text-[12px] leading-5">
        <table className="w-full border-collapse">
          <tbody>
            {highlighted.lines.map((lineHtml, lineIdx) => (
              <tr key={lineIdx} className="hover:bg-[#FAF9F6]/80">
                <td
                  data-testid="code-line-number"
                  className="w-10 select-none border-r border-[#EFECE5] bg-[#FAF9F6]/60 px-2.5 text-right align-top text-[11px] text-slate-400 tabular-nums"
                >
                  {lineIdx + 1}
                </td>
                <td className="px-3 align-top whitespace-pre text-slate-800">
                  <code
                    className="hljs !bg-transparent !p-0"
                    dangerouslySetInnerHTML={{ __html: lineHtml || " " }}
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {cell.outputs && cell.outputs.length > 0 ? (
        <div
          data-testid="notebook-cell-outputs"
          className="space-y-2 border-t border-[#E6E4DD] bg-[#FAF9F6]/70 px-3 py-2.5"
        >
          {cell.outputs.map((output, outIdx) => (
            <NotebookCellOutput key={outIdx} output={output} />
          ))}
        </div>
      ) : null}
    </div>
  );
}

function NotebookCellOutput({ output }: { output: NotebookOutputPreview }) {
  if (output.outputType === "error") {
    const tracebackText = output.traceback?.length
      ? output.traceback.join("\n")
      : output.text;
    return (
      <div
        data-testid="notebook-output-error"
        className="rounded-lg border border-rose-200 bg-rose-50/75 p-2.5 font-mono text-[11.5px] text-rose-900"
      >
        <div className="flex items-center gap-1.5 font-semibold text-rose-800">
          <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
          <span>
            {output.ename ?? "Error"}
            {output.evalue ? `: ${output.evalue}` : ""}
          </span>
        </div>
        {tracebackText ? (
          <pre className="mt-1.5 max-h-56 overflow-auto whitespace-pre-wrap text-[11px] leading-4.5 text-rose-900/90">
            {tracebackText}
          </pre>
        ) : null}
      </div>
    );
  }

  return (
    <div className="space-y-2">
      {output.imagePng ? (
        <div className="overflow-auto rounded-lg border border-[#E6E4DD] bg-white p-2">
          <img
            data-testid="notebook-output-image"
            src={output.imagePng}
            alt="Notebook PNG output"
            className="max-h-96 max-w-full object-contain"
          />
        </div>
      ) : null}
      {!output.imagePng && output.imageJpeg ? (
        <div className="overflow-auto rounded-lg border border-[#E6E4DD] bg-white p-2">
          <img
            data-testid="notebook-output-image"
            src={output.imageJpeg}
            alt="Notebook JPEG output"
            className="max-h-96 max-w-full object-contain"
          />
        </div>
      ) : null}
      {!output.imagePng && !output.imageJpeg && output.imageSvg ? (
        <div className="overflow-auto rounded-lg border border-[#E6E4DD] bg-white p-2">
          <img
            data-testid="notebook-output-svg"
            src={output.imageSvg}
            alt="Notebook SVG output"
            className="max-h-96 max-w-full object-contain"
          />
        </div>
      ) : null}
      {!output.imagePng && !output.imageJpeg && !output.imageSvg && output.html ? (
        <iframe
          data-testid="notebook-output-html"
          title="Notebook HTML output"
          sandbox="allow-scripts"
          referrerPolicy="no-referrer"
          srcDoc={wrapSandboxedHtmlDoc(output.html)}
          className="h-64 w-full rounded-lg border border-[#E6E4DD] bg-white"
        />
      ) : null}
      {output.text ? (
        <pre
          data-testid="notebook-output-text"
          className={`max-h-60 overflow-auto rounded-lg border px-2.5 py-2 font-mono text-[11.5px] leading-5 whitespace-pre-wrap ${
            output.streamName === "stderr"
              ? "border-amber-200 bg-amber-50/70 text-amber-950"
              : "border-[#E6E4DD] bg-white text-slate-700"
          }`}
        >
          {output.text}
        </pre>
      ) : null}
    </div>
  );
}

export interface NotebookPreviewProps {
  name?: string;
  cells?: NotebookCellPreview[];
  content?: string;
  language?: string | null;
  totalCells?: number;
  truncated?: boolean;
  parseError?: string | null;
  expanded?: boolean;
}

export function NotebookPreview({
  name,
  cells,
  content,
  language,
  totalCells,
  truncated,
  parseError,
  expanded = false,
}: NotebookPreviewProps) {
  const { locale } = useI18n();
  const parsed = useMemo(
    () =>
      parseNotebookPreview({
        cells,
        content,
        language,
        totalCells,
        truncated,
        parseError,
      }),
    [cells, content, language, totalCells, truncated, parseError],
  );

  if (parsed.parseError) {
    return (
      <div
        data-testid="notebook-preview-fallback"
        className="space-y-2 rounded-xl border border-amber-200 bg-amber-50/60 p-3 text-[12px] text-amber-900"
      >
        <div className="flex items-center gap-1.5 font-medium">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>
            {locale === "zh"
              ? "Notebook JSON 已截断或格式不完整，以下展示原始内容。"
              : "Notebook JSON is truncated or malformed; showing raw content."}
          </span>
        </div>
        {content ? (
          <pre className="max-h-96 overflow-auto rounded-lg border border-[#E6E4DD] bg-white p-3 font-mono text-[11.5px] text-slate-700">
            {content}
          </pre>
        ) : null}
      </div>
    );
  }

  return (
    <div
      data-testid="notebook-preview"
      className={`flex flex-col gap-3 ${expanded ? "min-h-full" : "max-h-96 overflow-auto"}`}
    >
      {/* Notebook Metadata Strip */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#E6E4DD] bg-[#FAF9F6] px-3 py-1.5 text-[11.5px] text-slate-600">
        <div className="flex items-center gap-2">
          <BookOpen className="h-3.5 w-3.5 text-emerald-700" />
          <span className="font-medium text-slate-800">
            {name ?? (locale === "zh" ? "只读 Notebook" : "Read-only Notebook")}
          </span>
          {parsed.language ? (
            <span className="rounded bg-[#EFECE5] px-1.5 py-0.5 font-mono text-[10px] uppercase text-slate-600">
              {parsed.language}
            </span>
          ) : null}
        </div>
        <span className="font-mono text-[11px] text-slate-500">
          {locale === "zh"
            ? `${parsed.cells.length}${parsed.totalCells && parsed.totalCells > parsed.cells.length ? ` / ${parsed.totalCells}` : ""} 个单元格`
            : `${parsed.cells.length}${parsed.totalCells && parsed.totalCells > parsed.cells.length ? ` / ${parsed.totalCells}` : ""} cells`}
        </span>
      </div>

      {parsed.cells.length === 0 ? (
        <div className="flex items-center gap-2 rounded-xl border border-[#E6E4DD] bg-[#FAF9F6] p-4 text-[12.5px] text-slate-500">
          <Terminal className="h-4 w-4 text-slate-400" />
          <span>
            {locale === "zh" ? "该 Notebook 不包含可展示的单元格。" : "This notebook contains no cells."}
          </span>
        </div>
      ) : (
        <div className="space-y-3">
          {parsed.cells.map((cell, index) => {
            if (cell.cellType === "markdown") {
              return (
                <div
                  key={index}
                  data-testid="notebook-markdown-cell"
                  data-cell-index={index}
                  className="rounded-xl border border-[#E6E4DD] bg-white px-4 py-3 shadow-2xs"
                >
                  <MarkdownRenderer content={cell.source} density="preview" />
                </div>
              );
            }
            if (cell.cellType === "raw") {
              return (
                <div
                  key={index}
                  data-testid="notebook-raw-cell"
                  data-cell-index={index}
                  className="overflow-hidden rounded-xl border border-[#E6E4DD] bg-[#FAF9F6]"
                >
                  <div className="flex items-center gap-1.5 border-b border-[#E6E4DD] px-3 py-1 font-mono text-[10.5px] text-slate-500">
                    <FileText className="h-3 w-3" />
                    <span>RAW</span>
                  </div>
                  <pre className="overflow-x-auto p-3 font-mono text-[12px] leading-5 text-slate-700 whitespace-pre-wrap">
                    {cell.source}
                  </pre>
                </div>
              );
            }
            return (
              <NotebookCodeCell
                key={index}
                cell={cell}
                language={parsed.language}
                index={index}
              />
            );
          })}
        </div>
      )}

      {parsed.truncated ? (
        <p className="rounded-md border border-amber-200 bg-amber-50 px-2.5 py-1.5 font-mono text-[11px] text-amber-800">
          {locale === "zh"
            ? "Notebook 预览已截断，请下载完整 .ipynb 文件查看全部单元格与输出。"
            : "Notebook preview is truncated. Download the full .ipynb file to inspect all cells and outputs."}
        </p>
      ) : null}
    </div>
  );
}
