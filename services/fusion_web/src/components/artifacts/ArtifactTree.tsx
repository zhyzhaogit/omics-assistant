import {
  Database,
  Download as DownloadIcon,
  Eye,
  Image,
  NotebookTabs,
} from "lucide-react";
import { Button } from "../ui/button";
import { MarkdownRenderer } from "../markdown/MarkdownRenderer";
import { ScrollArea } from "../ui/scroll-area";
import { Separator } from "../ui/separator";
import {
  type Artifact,
  type ArtifactPreviewState,
  useBiomniStore,
} from "../../store/useBiomniStore";
import { useI18n } from "../../i18n";
function ArtifactIcon({ artifact }: { artifact: Artifact }) {
  if (artifact.type === "image")
    return <Image className="h-3.5 w-3.5 text-slate-500" />;
  if (artifact.type === "notebook")
    return <NotebookTabs className="h-3.5 w-3.5 text-slate-500" />;
  return <Database className="h-3.5 w-3.5 text-slate-500" />;
}
function ArtifactRow({ artifact }: { artifact: Artifact }) {
  const { t } = useI18n();
  const activeSessionId = useBiomniStore((state) => state.activeSessionId);
  const previewArtifact = useBiomniStore((state) => state.previewArtifact);
  const href =
    artifact.id.startsWith("artifact-") &&
    activeSessionId &&
    !activeSessionId.startsWith("fusion-deseq2")
      ? `/chat/sessions/${activeSessionId}/artifacts/${artifact.id}/content`
      : undefined;
  return (
    <li
      data-testid="artifact-row"
      className="group flex items-center gap-2 rounded-md px-2 py-1.5 hover:bg-slate-100"
    >
      <ArtifactIcon artifact={artifact} />
      <div className="min-w-0 flex-1">
        <p className="truncate text-[13px] text-slate-700">
          {artifact.filename}
        </p>
        <p className="font-mono text-[11px] text-slate-400">
          {artifact.size} · {artifact.generatedAt}
        </p>
      </div>
      <div className="flex opacity-0 transition group-hover:opacity-100">
        <Button
          type="button"
          data-testid="artifact-preview-button"
          aria-label={t("previewArtifactAria", { title: artifact.filename })}
          title={t("preview")}
          className="h-7 w-7 px-0"
          onClick={() => void previewArtifact(artifact.id)}
        >
          <Eye className="h-3.5 w-3.5" />
        </Button>
        {href ? (
          <a
            href={href}
            download
            aria-label={t("downloadArtifactAria", { title: artifact.filename })}
            title={t("download")}
            className="ml-1 inline-flex h-7 w-7 items-center justify-center rounded-md border border-slate-200 bg-white px-0 text-slate-700 transition hover:bg-slate-100"
          >
            <DownloadIcon className="h-3.5 w-3.5" />
          </a>
        ) : (
          <Button
            type="button"
            aria-label={t("downloadArtifactAria", { title: artifact.filename })}
            title={t("download")}
            className="ml-1 h-7 w-7 px-0"
          >
            <DownloadIcon className="h-3.5 w-3.5" />
          </Button>
        )}
      </div>
    </li>
  );
}
export function ArtifactPreviewPanel({
  preview,
  expanded = false,
}: {
  preview: ArtifactPreviewState;
  expanded?: boolean;
}) {
  const { t } = useI18n();
  if (preview.kind === "table") {
    return (
      <div className={`artifact-preview-table overflow-auto rounded-md border border-slate-200 bg-slate-50 ${expanded ? "h-full" : "max-h-40"}`}>
        <table className="w-full border-collapse font-mono text-[12px] text-slate-700">
          <thead className="sticky top-0 bg-slate-100 text-slate-900">
            <tr>
              {(preview.columns ?? []).map((column) => (
                <th
                  key={column}
                  className="border-b border-slate-200 px-2 py-1 text-left font-medium"
                >
                  {column}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {(preview.rows ?? []).map((row, rowIndex) => (
              <tr key={`${rowIndex}-${row.join("|")}`} className="odd:bg-white">
                {row.map((cell, cellIndex) => (
                  <td
                    key={`${cellIndex}-${cell}`}
                    className="border-b border-slate-100 px-2 py-1"
                  >
                    {cell}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        {preview.truncated ? (
          <p className="px-2 py-1 font-mono text-[10px] text-slate-400">
            {t("previewTruncated")}
          </p>
        ) : null}
      </div>
    );
  }
  if (preview.kind === "image" && preview.contentUrl) {
    return (
      <div className={`rounded-md border border-slate-200 bg-slate-50 p-2 ${expanded ? "flex h-full items-center justify-center overflow-auto" : ""}`}>
        <img
          className={`artifact-preview-image w-full rounded object-contain ${expanded ? "max-h-full" : "max-h-40"}`}
          src={preview.contentUrl}
          alt={preview.name ?? t("artifactPreviewAlt")}
        />
      </div>
    );
  }
  if (preview.kind === "markdown") {
    return (
      <div className={`artifact-preview-text overflow-auto rounded-md border border-slate-200 bg-white p-3 ${expanded ? "h-full" : "max-h-40"}`}>
        <MarkdownRenderer content={preview.content ?? ""} density="preview" />
        {preview.truncated ? (
          <p className="mt-2 font-mono text-[10px] text-slate-400">
            {t("previewTruncated")}
          </p>
        ) : null}
      </div>
    );
  }
  if (preview.kind === "link" && preview.contentUrl) {
    return (
      <a
        className="artifact-preview-text block truncate rounded-md bg-slate-100 p-2 font-mono text-[11px] text-blue-700"
        href={preview.contentUrl}
      >
        {preview.contentUrl}
      </a>
    );
  }
  return (
    <pre className={`artifact-preview-text overflow-auto rounded-md bg-slate-100 p-3 font-mono text-[12px] leading-5 text-slate-700 ${expanded ? "h-full" : "max-h-40"}`}>
      {preview.content ?? t("selectArtifactPreview")}
    </pre>
  );
}
export function ArtifactTree() {
  const { t } = useI18n();
  const artifacts = useBiomniStore((state) => state.artifacts);
  const replayUrl = useBiomniStore((state) => state.replayUrl);
  const createReplayLink = useBiomniStore((state) => state.createReplayLink);
  return (
    <section id="artifact-tree" className="min-h-0 flex-1 p-4">
      <div className="mb-2 flex items-center justify-between">
        <h2 className="text-[16px] font-semibold text-slate-900">{t("results")}</h2>
        <Button
          type="button"
          className="h-7 px-2 text-[12px]"
          onClick={() => void createReplayLink()}
        >
          {t("replay")}
        </Button>
      </div>
      <ScrollArea className="h-full">
        {artifacts.length === 0 ? (
          <p className="rounded-md border border-dashed border-slate-200 bg-slate-50 px-3 py-4 text-[14px] leading-6 text-slate-500">
            {t("resultsEmpty")}
          </p>
        ) : (
          <ul className="space-y-0.5 pl-3">
            {artifacts.map((artifact) => (
              <ArtifactRow key={artifact.id} artifact={artifact} />
            ))}
          </ul>
        )}
        {replayUrl ? (
          <>
            <Separator className="my-3" />
            <a
              className="mt-2 block truncate font-mono text-[11px] text-blue-700"
              href={replayUrl}
              target="_blank"
              rel="noreferrer"
            >
              {replayUrl}
            </a>
          </>
        ) : null}
      </ScrollArea>
    </section>
  );
}
