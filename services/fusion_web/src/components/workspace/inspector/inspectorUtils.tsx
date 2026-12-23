import {
  FileCode2,
  FileImage,
  FileSpreadsheet,
  FileText,
  Globe,
  NotebookTabs,
} from 'lucide-react';
import type { Artifact } from '../../../store/useOmicsStore';
import { isCodeFilename } from '../../../utils/codeLanguage';
import { cn } from '../../../lib/utils';
import type { TraceAccordionRecord } from '../TraceAccordion';

export function ArtifactKindIcon({ artifact, active }: { artifact: Artifact; active?: boolean }) {
  const lower = (artifact.filename || artifact.path || '').toLowerCase();
  const kind = (artifact.previewKind || '').toLowerCase();
  const baseCls = cn('h-3.5 w-3.5 shrink-0', active && 'text-emerald-700 dark:text-emerald-300');
  if (artifact.type === 'image' || kind === 'image') {
    return <FileImage className={cn(baseCls, !active && 'text-amber-600 dark:text-amber-400')} />;
  }
  if (/\.(csv|tsv|xlsx?|parquet)$/.test(lower)) {
    return <FileSpreadsheet className={cn(baseCls, !active && 'text-emerald-600 dark:text-emerald-400')} />;
  }
  if (artifact.type === 'notebook' || kind === 'notebook' || lower.endsWith('.ipynb')) {
    return <NotebookTabs className={cn(baseCls, !active && 'text-violet-600 dark:text-violet-400')} />;
  }
  if (kind === 'html' || lower.endsWith('.html') || lower.endsWith('.htm')) {
    return <Globe className={cn(baseCls, !active && 'text-sky-600 dark:text-sky-400')} />;
  }
  if (kind === 'code' || isCodeFilename(lower)) {
    return <FileCode2 className={cn(baseCls, !active && 'text-emerald-600 dark:text-emerald-400')} />;
  }
  return <FileText className={cn(baseCls, !active && 'text-muted-foreground')} />;
}

export function buildExecutionTraceMarkdown(
  title: string,
  sessionId: string,
  traces: TraceAccordionRecord[],
): string {
  const lines = [
    `# Execution Trace — ${title}`,
    `Session ID: ${sessionId}`,
    `Exported: ${new Date().toISOString()}`,
    '',
  ];
  for (const tr of traces) {
    lines.push(
      `## ${tr.title} (${tr.status}${tr.duration && tr.duration !== '—' ? ` · ${tr.duration}` : ''})`,
    );
    if (tr.code) {
      lines.push(`\`\`\`${tr.language ?? ''}\n${tr.code}\n\`\`\``);
    }
    if (tr.stdout) {
      lines.push('STDOUT:\n```text\n' + tr.stdout + '\n```');
    }
    if (tr.stderr) {
      lines.push('STDERR:\n```text\n' + tr.stderr + '\n```');
    }
    lines.push('');
  }
  return lines.join('\n');
}
