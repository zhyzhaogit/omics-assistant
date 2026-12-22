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
      className="overflow-hidden rounded-xl border border-border/20 bg-card"
    >
      <div className="flex items-center justify-between border-b border-border/15 bg-sidebar/60 px-3 py-1.5 text-[11px]">
        <div className="flex items-center gap-2 font-mono text-muted-foreground">
          <Code2 className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" />
          <span data-testid="notebook-exec-count" className="font-semibold text-emerald-700 dark:text-emerald-300">
            {execLabel}
          </span>
        </div>
        <span className="rounded bg-muted px-1.5 py-0.5 font-mono text-[10px] font-medium uppercase text-muted-foreground">
          {badge}
        </span>
      </div>

      <div className="overflow-x-auto bg-card py-2 font-mono text-[12px] leading-5">
        <table className="w-full border-collapse">
          <tbody>
            {highlighted.lines.map((lineHtml, lineIdx) => (
              <tr key={lineIdx} className="hover:bg-muted/50">
                <td
                  data-testid="code-line-number"
                  className="w-10 select-none border-r border-border/15 bg-sidebar/40 px-2.5 text-right align-top text-[11px] text-muted-foreground tabular-nums"
                >
                  {lineIdx + 1}
                </td>
                <td className="px-3 align-top whitespace-pre text-foreground">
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
          className="space-y-2 border-t border-border/15 bg-sidebar/40 px-3 py-2.5"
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
        className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-2.5 font-mono text-[11.5px] text-rose-800 dark:text-rose-200"
      >
        <div className="flex items-center gap-1.5 font-semibold text-rose-700 dark:text-rose-300">
          <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
          <span>
            {output.ename ?? "Error"}
            {output.evalue ? `: ${output.evalue}` : ""}
          </span>
        </div>
        {tracebackText ? (
          <pre className="mt-1.5 max-h-56 overflow-auto whitespace-pre-wrap text-[11px] leading-4.5 text-rose-900/90 dark:text-rose-200/90">
            {tracebackText}
          </pre>
        ) : null}
      </div>
    );
  }

  return (
    <div className="space-y-2">
      {output.imagePng ? (
        <div className="overflow-auto rounded-lg border border-border/20 bg-card p-2">
          <img
            data-testid="notebook-output-image"
            src={output.imagePng}
            alt="Notebook PNG output"
            className="max-h-96 max-w-full object-contain"
          />
        </div>
      ) : null}
      {!output.imagePng && output.imageJpeg ? (
        <div className="overflow-auto rounded-lg border border-border/20 bg-card p-2">
          <img
            data-testid="notebook-output-image"
            src={output.imageJpeg}
            alt="Notebook JPEG output"
            className="max-h-96 max-w-full object-contain"
          />
        </div>
      ) : null}
      {!output.imagePng && !output.imageJpeg && output.imageSvg ? (
        <div className="overflow-auto rounded-lg border border-border/20 bg-card p-2">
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
          className="h-64 w-full rounded-lg border border-border/20 bg-card"
        />
      ) : null}
      {output.text ? (
        <pre
          data-testid="notebook-output-text"
          className={`max-h-60 overflow-auto rounded-lg border px-2.5 py-2 font-mono text-[11.5px] leading-5 whitespace-pre-wrap ${
            output.streamName === "stderr"
              ? "border-amber-500/30 bg-amber-500/10 text-amber-900 dark:text-amber-200"
              : "border-border/20 bg-card text-foreground"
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
        className="space-y-2 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-[12px] text-amber-900 dark:text-amber-200"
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
          <pre className="max-h-96 overflow-auto rounded-lg border border-border/20 bg-card p-3 font-mono text-[11.5px] text-foreground">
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
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border/20 bg-sidebar/60 px-3 py-1.5 text-[11.5px] text-muted-foreground">
        <div className="flex items-center gap-2">
          <BookOpen className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" />
          <span className="font-medium text-foreground">
            {name ?? (locale === "zh" ? "只读 Notebook" : "Read-only Notebook")}
          </span>
          {parsed.language ? (
            <span className="rounded bg-muted px-1.5 py-0.5 font-mono text-[10px] uppercase text-muted-foreground">
              {parsed.language}
            </span>
          ) : null}
        </div>
        <span className="font-mono text-[11px] text-muted-foreground">
          {locale === "zh"
            ? `${parsed.cells.length}${parsed.totalCells && parsed.totalCells > parsed.cells.length ? ` / ${parsed.totalCells}` : ""} 个单元格`
            : `${parsed.cells.length}${parsed.totalCells && parsed.totalCells > parsed.cells.length ? ` / ${parsed.totalCells}` : ""} cells`}
        </span>
      </div>

      {parsed.cells.length === 0 ? (
        <div className="flex items-center gap-2 rounded-xl border border-border/20 bg-sidebar/50 p-4 text-[12.5px] text-muted-foreground">
          <Terminal className="h-4 w-4 text-muted-foreground" />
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
                  className="rounded-xl border border-border/20 bg-card px-4 py-3"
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
                  className="overflow-hidden rounded-xl border border-border/20 bg-sidebar/40"
                >
                  <div className="flex items-center gap-1.5 border-b border-border/15 px-3 py-1 font-mono text-[10.5px] text-muted-foreground">
                    <FileText className="h-3 w-3" />
                    <span>RAW</span>
                  </div>
                  <pre className="overflow-x-auto p-3 font-mono text-[12px] leading-5 text-foreground whitespace-pre-wrap">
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
        <p className="rounded-md border border-amber-500/30 bg-amber-500/10 px-2.5 py-1.5 font-mono text-[11px] text-amber-800 dark:text-amber-300">
          {locale === "zh"
            ? "Notebook 预览已截断，请下载完整 .ipynb 文件查看全部单元格与输出。"
            : "Notebook preview is truncated. Download the full .ipynb file to inspect all cells and outputs."}
        </p>
      ) : null}
    </div>
  );
}
