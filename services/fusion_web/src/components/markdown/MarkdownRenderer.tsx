import { createContext, memo, useContext, useMemo, useState } from 'react';
import ReactMarkdown, { type Components, defaultUrlTransform } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import 'katex/dist/katex.min.css';
import {
  Activity,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  FileSpreadsheet,
  FileText,
  Image,
  Sparkles,
  Terminal,
} from 'lucide-react';
import { parseArtifactSnapshotPath, resolveArtifactReference } from '../../store/reducers/artifactReducer';
import { useOmicsStore } from '../../store/useOmicsStore';
import { useI18n } from '../../i18n';

type MarkdownDensity = 'chat' | 'preview' | 'compact';

interface MarkdownRendererProps {
  content: string;
  density?: MarkdownDensity;
  className?: string;
  staticGuide?: boolean;
  /** null marks an unbound live reply. Only historical messages may omit the run ID. */
  runId?: string | null;
}

function densityClass(density: MarkdownDensity): string {
  if (density === 'preview') return 'omics-markdown-preview';
  if (density === 'compact') return 'omics-markdown-compact';
  return 'omics-markdown-chat';
}

const ARTIFACT_EXT_REGEX = /^[\w\-.]+\.(csv|tsv|png|jpe?g|svg|pdf|txt|json|md|parquet|h5ad|rds|html|ipynb)$/i;

const SCRIPT_ARTIFACT_EXT_REGEX = /^[\w\-.]+\.(py|r|sh)$/i;

const MarkdownLinkContext = createContext(false);

const SANDBOX_PREFIX = 'sandbox:/mnt/data/';
const WORKSPACE_LINK =
  /^sandbox:\/app\/workspace\/users\/user-[a-zA-Z0-9_-]+\/projects\/([a-zA-Z0-9_-]+)\/sessions\/([a-zA-Z0-9_-]+)\/([^/]+)$/;

function isArtifactReference(text: string, knownFilenames?: Set<string>): boolean {
  const trimmed = text.trim();
  if (!trimmed || /^(?:[a-z][a-z0-9+.-]*:|[\/#])/i.test(trimmed)) return false;
  if (trimmed.split('/').includes('..')) return false;
  const filename = trimmed.split('/').pop() || '';
  if (filename.length > 80) return false;
  if (ARTIFACT_EXT_REGEX.test(filename)) return true;
  if (SCRIPT_ARTIFACT_EXT_REGEX.test(filename) && knownFilenames?.has(filename.toLowerCase())) {
    return true;
  }
  return false;
}

function getArtifactFileType(filename: string): 'image' | 'table' | 'data' {
  const lower = filename.toLowerCase();
  if (/\.(png|jpe?g|svg|gif|webp)$/.test(lower)) return 'image';
  if (/\.(csv|tsv|parquet|xlsx|xls)$/.test(lower)) return 'table';
  return 'data';
}

export function ArtifactFilePill({
  filename,
  reference,
  chat,
  runId,
  sessionId,
}: {
  filename: string;
  reference?: string;
  chat?: boolean;
  runId?: string | null;
  sessionId?: string;
}) {
  const { t } = useI18n();
  const withinLink = useContext(MarkdownLinkContext);
  const [unresolved, setUnresolved] = useState(false);
  const previewArtifactByName = useOmicsStore((state) => state.previewArtifactByName);
  const target = reference ?? filename;
  const artifacts = useOmicsStore((state) => state.artifacts);
  const runs = useOmicsStore((state) => state.runs);
  const isStreaming = useOmicsStore((state) => state.isStreaming);
  const resolution = useMemo(() => {
    if (runId === null) return 'text';
    if (!chat) return 'preview';
    const artifact = resolveArtifactReference(artifacts, target, runId);
    if (!artifact) {
      const ambiguous = artifacts.some((item) => resolveArtifactReference([item], target, runId));
      return ambiguous || reference ? 'unresolved' : 'text';
    }
    if (!runId) {
      const snapshot = parseArtifactSnapshotPath(artifact.path ?? '');
      const exactPath = target.replace(/^(\.\/)+/, '') === artifact.path;
      if (snapshot && !exactPath && (isStreaming || runs.length !== 1 || runs[0].id !== snapshot.runId)) {
        return 'text';
      }
      if (!snapshot && (isStreaming || (runs.length > 1 && !(reference && exactPath)))) return 'text';
    }
    return 'preview';
  }, [artifacts, chat, isStreaming, reference, runId, runs, target]);
  const type = getArtifactFileType(filename);
  const Icon = type === 'image' ? Image : type === 'table' ? FileSpreadsheet : FileText;

  const handleClick = async (e: React.MouseEvent) => {
    e.preventDefault();
    e.stopPropagation();
    if (runId === null) return;
    if (sessionId) {
      const state = useOmicsStore.getState();
      if (state.activeSessionId !== sessionId || state.loadedSessionId !== sessionId) return;
    }
    const found = await previewArtifactByName(target, runId);
    setUnresolved(!found);
  };

  // Inline code inside a normal link must not turn into a nested interactive button.
  if (withinLink || resolution === 'text') return <code>{filename}</code>;
  if (resolution === 'unresolved') {
    return (
      <span>
        <code>{filename}</code>
        <span role="status" className="ml-1 text-xs text-muted-foreground">
          {t('artifactReferenceUnresolved')}
        </span>
      </span>
    );
  }

  return (
    <>
      <button
        type="button"
        data-testid="artifact-file-pill"
        data-filename={filename}
        onClick={handleClick}
        className="inline-flex items-center gap-1 px-1.5 py-0 mx-0.5 rounded-md text-emerald-800 dark:text-emerald-300 bg-emerald-500/10 border border-emerald-500/25 hover:bg-emerald-500/20 hover:border-emerald-500/40 font-medium text-[12px] leading-[1.4] transition-colors cursor-pointer align-baseline group select-none"
        title={t('previewArtifactTooltip')}
        aria-label={`${t('preview')} ${filename}`}
      >
        <Icon className="h-3 w-3 flex-shrink-0 text-emerald-700 dark:text-emerald-400" />
        <span className="font-mono text-[12px] leading-[1.4]">{filename}</span>
      </button>
      {unresolved && (
        <span role="status" className="ml-1 text-xs text-amber-700 dark:text-amber-300">
          {t('artifactReferenceUnresolved')}
        </span>
      )}
    </>
  );
}

function CollapsibleCodeBlock({
  language,
  code,
  defaultExpanded = false,
}: {
  language?: string;
  code: string;
  defaultExpanded?: boolean;
}) {
  const { t } = useI18n();
  const [isExpanded, setIsExpanded] = useState(defaultExpanded);
  const [copied, setCopied] = useState(false);

  const cleanCode = code.replace(/\n$/, '');
  const lines = cleanCode.split('\n');
  const lineCount = lines.length;
  const normalizedLang = (language ?? '').trim().toLowerCase();

  const isShortPlainTextBlock =
    lineCount <= 3 &&
    (normalizedLang === 'text' ||
      normalizedLang === 'plaintext' ||
      normalizedLang === 'txt' ||
      normalizedLang === 'formula');

  if (isShortPlainTextBlock) {
    return (
      <pre
        data-testid="inline-text-block"
        className="my-2 overflow-x-auto rounded-lg border border-border/20 bg-sidebar/50 px-3.5 py-2 font-mono text-[12.5px] leading-relaxed text-foreground"
      >
        <code>{cleanCode}</code>
      </pre>
    );
  }

  const isObservation = language?.toLowerCase() === 'observation';
  const isThought = language?.toLowerCase() === 'thought' || language?.toLowerCase() === 'think';

  const displayLang = isObservation
    ? 'OBSERVATION'
    : isThought
      ? 'THINKING'
      : language
        ? language.toUpperCase()
        : 'SCRIPT';

  const customLabel = isObservation ? '执行观测数据 (Observation)' : isThought ? '思考过程' : null;

  const handleCopy = async (e: React.MouseEvent) => {
    e.stopPropagation();
    try {
      await navigator.clipboard.writeText(cleanCode);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // ignore clipboard error
    }
  };

  return (
    <div
      data-testid="collapsible-code-block"
      className={`my-2.5 rounded-lg border overflow-hidden text-[13px] font-sans ${
        isObservation
          ? 'border-blue-500/25 bg-blue-500/10'
          : isThought
            ? 'border-amber-500/25 bg-amber-500/10'
            : 'border-border/20 bg-sidebar/50'
      }`}
    >
      <div
        role="button"
        tabIndex={0}
        onClick={() => setIsExpanded((prev) => !prev)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            setIsExpanded((prev) => !prev);
          }
        }}
        className="flex items-center justify-between px-3 py-2 cursor-pointer hover:bg-sidebar-accent/70 select-none transition-colors border-b border-transparent data-[open=true]:border-border/15"
        data-open={isExpanded}
        aria-expanded={isExpanded}
      >
        <div className="flex items-center gap-2 text-foreground/85 min-w-0">
          {isExpanded ? (
            <ChevronDown className="h-4 w-4 text-muted-foreground shrink-0 transition-transform" />
          ) : (
            <ChevronRight className="h-4 w-4 text-muted-foreground shrink-0 transition-transform" />
          )}
          {isThought ? (
            <Sparkles className="h-3.5 w-3.5 text-amber-600 dark:text-amber-400 shrink-0" />
          ) : isObservation ? (
            <Activity className="h-3.5 w-3.5 text-blue-600 dark:text-blue-400 shrink-0" />
          ) : (
            <Terminal className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
          )}
          <span
            className={`font-semibold text-[11px] px-1.5 py-0.5 rounded tracking-wide font-mono shrink-0 ${
              isThought
                ? 'bg-amber-500/15 text-amber-800 dark:text-amber-300 border border-amber-500/30'
                : isObservation
                  ? 'bg-blue-500/15 text-blue-800 dark:text-blue-300 border border-blue-500/30'
                  : 'bg-muted text-foreground'
            }`}
          >
            {displayLang}
          </span>
          {customLabel ? <span className="text-foreground/85 text-xs font-medium truncate">{customLabel}</span> : null}
          <span className="text-muted-foreground text-xs font-mono shrink-0">
            {lineCount} {lineCount === 1 ? 'line' : 'lines'}
          </span>
          <span className="text-muted-foreground/75 text-xs truncate hidden sm:inline">
            {isExpanded ? `(${t('collapseCode')})` : `(${t('expandCode')})`}
          </span>
        </div>
        <div className="flex items-center gap-1.5 shrink-0 ml-2">
          <button
            type="button"
            data-testid="copy-code-button"
            onClick={handleCopy}
            className="flex items-center gap-1 px-2 py-0.5 text-xs text-muted-foreground hover:text-foreground rounded hover:bg-sidebar-accent transition cursor-pointer"
            title={t('copyCode')}
            aria-label={t('copyCode')}
          >
            {copied ? (
              <>
                <Check className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" />
                <span className="text-emerald-600 dark:text-emerald-400 font-medium">{t('codeCopied')}</span>
              </>
            ) : (
              <>
                <Copy className="h-3.5 w-3.5 text-muted-foreground" />
                <span>{t('copyCode')}</span>
              </>
            )}
          </button>
        </div>
      </div>
      {isExpanded ? (
        <div className="border-t border-border/15 bg-card text-foreground p-3 overflow-x-auto text-[12px] font-mono leading-relaxed max-h-[500px]">
          <pre className="p-0 m-0 bg-transparent border-0 text-foreground font-mono">
            <code>{cleanCode}</code>
          </pre>
        </div>
      ) : null}
    </div>
  );
}

function normalizeLaTeX(content: string): string {
  if (!content) return '';

  // Split by code blocks (fenced code blocks and inline code) so code remains verbatim
  const parts = content.split(/(```[\s\S]*?```|`[^`\n]+`)/g);
  return parts
    .map((part, index) => {
      // Odd indices are code blocks, preserve untouched
      if (index % 2 === 1) return part;

      // 1. Standard LaTeX display math: \[ ... \] -> $$ ... $$
      let res = part.replace(/\\\[([\s\S]*?)\\\]/g, (_, formula) => {
        return `\n\n$$\n${formula.trim()}\n$$\n\n`;
      });

      // 2. Bracket display math where leading backslash was dropped: [ \command ... ] (not followed by '(')
      res = res.replace(/(?<!\\)\[\s*(\\[a-zA-Z]+[\s\S]*?)\s*\](?!\()/g, (_, formula) => {
        return `\n\n$$\n${formula.trim()}\n$$\n\n`;
      });

      // 3. Standard LaTeX inline math: \( ... \) -> $ ... $
      res = res.replace(/\\\(([\s\S]*?)\\\)/g, (_, formula) => {
        return `$${formula.trim()}$`;
      });

      return res;
    })
    .join('');
}

function preprocessMarkdown(raw: string): string {
  if (!raw) return '';

  // 1. 规范化 LaTeX 数学公式（将 \[ ... \]、[ \command ... ]、\( ... \) 转换为 KaTeX 可解析格式）
  let text = normalizeLaTeX(raw);

  // 2. 将 <execute> ... </execute> 转换为 Markdown 代码块（兼容流式或截断未闭合场景）
  text = text.replace(/<execute>([\s\S]*?)(?:<\/execute>|$)/gi, (_, code) => {
    const trimmed = code.trim();
    if (!trimmed) return '';
    let lang = 'python';
    if (/^#!(?:R|r)/.test(trimmed)) {
      lang = 'r';
    } else if (/^#!(?:BASH|bash|\/bin\/bash|\/bin\/sh)/.test(trimmed)) {
      lang = 'bash';
    }
    return `\n\n\`\`\`${lang}\n${trimmed}\n\`\`\`\n\n`;
  });

  // 3. 将 <think> ... </think> 转换为 Markdown 代码块（兼容流式或截断未闭合场景）
  text = text.replace(/<think>([\s\S]*?)(?:<\/think>|$)/gi, (_, thought) => {
    const trimmed = thought.trim();
    if (!trimmed) return '';
    return `\n\n\`\`\`thought\n${trimmed}\n\`\`\`\n\n`;
  });

  // 3.5 将 <observation> ... </observation> 转换为 Markdown 代码块（兼容流式或截断未闭合场景），剥除 <solution>
  text = text.replace(/<observation>([\s\S]*?)(?:<\/observation>|$)/gi, (_, obs) => {
    const trimmed = obs.trim();
    if (!trimmed) return '';
    return `\n\n\`\`\`observation\n${trimmed}\n\`\`\`\n\n`;
  });
  text = text.replace(/<\/?(?:observation|think|execute|solution)>/gi, '');

  // 4. 将裸露的生信产物文件名包裹为反引号行内代码，以便渲染为可点击交互药丸（排除代码块与数学公式）
  const codeBlocks: string[] = [];
  const masked = text.replace(
    /(```[\s\S]*?```|`[^`\n]+`|\[[^\]]+\]\([^\)]+\)|\$\$[\s\S]*?\$\$|\$[^\$\n]+\$)/g,
    (match) => {
      codeBlocks.push(match);
      return `___MASKED_BLOCK_${codeBlocks.length - 1}___`;
    },
  );

  const highlighted = masked.replace(
    /(?<![a-zA-Z0-9_\/.\-])([a-zA-Z0-9_\-]+\.(?:csv|tsv|png|jpe?g|svg|pdf|txt|json|md|parquet|h5ad|rds|html))(?![a-zA-Z0-9_\/.\-])/gi,
    '`$1`',
  );

  return highlighted.replace(/___MASKED_BLOCK_(\d+)___/g, (_, idx) => codeBlocks[Number(idx)]);
}

function guideLink(href?: string): string | undefined {
  if (!href || !/^https:\/\//i.test(href)) return;
  try {
    const url = new URL(href);
    if (!url.username && !url.password) return url.href;
  } catch {
    // A malformed citation remains readable as text.
  }
}

export const MarkdownRenderer = memo(function MarkdownRenderer({
  content,
  density = 'chat',
  className = '',
  staticGuide = false,
  runId,
}: MarkdownRendererProps) {
  const artifacts = useOmicsStore((state) => state.artifacts);
  const projectId = useOmicsStore((state) => state.activeProjectId);
  const sessionId = useOmicsStore((state) =>
    state.loadedSessionId === state.activeSessionId ? state.activeSessionId : null,
  );
  const cloudFiles = useOmicsStore((state) => state.cloudFiles);
  const knownArtifactNames = useMemo(() => {
    const names = new Set<string>();
    for (const item of artifacts) {
      if (item.filename) names.add(item.filename.toLowerCase());
    }
    for (const item of cloudFiles) {
      if (item.filename) names.add(item.filename.toLowerCase());
    }
    return names;
  }, [artifacts, cloudFiles]);

  const rootClassName = ['oa-prose', 'omics-markdown', densityClass(density), className].filter(Boolean).join(' ');

  const processedContent = useMemo(() => (staticGuide ? content : preprocessMarkdown(content)), [content, staticGuide]);

  const markdownComponents: Components = useMemo(
    () => ({
      h1: ({ ...props }) => <h1 {...props} />,
      h2: ({ ...props }) => <h2 {...props} />,
      h3: ({ ...props }) => <h3 {...props} />,
      h4: ({ ...props }) => <h4 {...props} />,
      p: ({ ...props }) => <p {...props} />,
      strong: ({ ...props }) => <strong {...props} />,
      em: ({ ...props }) => <em {...props} />,
      ul: ({ ...props }) => <ul {...props} />,
      ol: ({ ...props }) => <ol {...props} />,
      li: ({ ...props }) => <li {...props} />,
      blockquote: ({ children, ...props }) => (
        <blockquote className="omics-markdown-blockquote" {...props}>
          {children}
        </blockquote>
      ),
      hr: ({ ...props }) => <hr {...props} />,
      table: ({ children, ...props }) => (
        <div className="omics-markdown-table-wrap">
          <table {...props}>{children}</table>
        </div>
      ),
      thead: ({ ...props }) => <thead {...props} />,
      tbody: ({ ...props }) => <tbody {...props} />,
      tr: ({ ...props }) => <tr {...props} />,
      th: ({ children, ...props }) => <th {...props}>{children}</th>,
      td: ({ children, ...props }) => <td {...props}>{children}</td>,
      pre: ({ children }) => <>{children}</>,
      code: ({ className, children, ...props }) => {
        const match = /language-(\w+)/.exec(className || '');
        const isInline = !match && !String(children).includes('\n');
        const codeText = String(children);

        if (isInline) {
          const trimmed = codeText.trim();
          if (!staticGuide && isArtifactReference(trimmed, knownArtifactNames)) {
            return <ArtifactFilePill chat={density === 'chat'} filename={trimmed} runId={runId} />;
          }
          return (
            <code
              className="rounded-md bg-sidebar px-1.5 py-0 font-mono text-[12px] leading-[1.4] text-foreground border border-border/20 align-baseline"
              {...props}
            >
              {children}
            </code>
          );
        }

        return <CollapsibleCodeBlock language={match ? match[1] : undefined} code={codeText} defaultExpanded={false} />;
      },
      a: ({ href, children, ...props }) => {
        if (staticGuide) {
          const url = guideLink(href);
          return url ? (
            <a href={url} target="_blank" rel="noopener noreferrer">
              {children}
            </a>
          ) : (
            <>{children}</>
          );
        }
        if (!href || href.startsWith(SANDBOX_PREFIX)) {
          const filename = href?.slice(SANDBOX_PREFIX.length) ?? '';
          if (density === 'chat' && runId && sessionId && ARTIFACT_EXT_REGEX.test(filename)) {
            return (
              <ArtifactFilePill chat filename={filename} reference={filename} runId={runId} sessionId={sessionId} />
            );
          }
          return <MarkdownLinkContext.Provider value={true}>{children}</MarkdownLinkContext.Provider>;
        }
        const text = typeof children === 'string' ? children.trim() : '';
        let reference = href;
        try {
          reference = decodeURIComponent(href);
        } catch {
          // Malformed URL escapes cannot identify a different local file.
        }
        if (isArtifactReference(reference, knownArtifactNames)) {
          const label = isArtifactReference(text, knownArtifactNames) ? text : reference.split('/').pop()!;
          return <ArtifactFilePill chat={density === 'chat'} filename={label} reference={reference} runId={runId} />;
        }
        return (
          <MarkdownLinkContext.Provider value={true}>
            <a
              href={href}
              target={href?.startsWith('#') ? undefined : '_blank'}
              rel={href?.startsWith('#') ? undefined : 'noreferrer noopener'}
              {...props}
            >
              {children}
            </a>
          </MarkdownLinkContext.Provider>
        );
      },
    }),
    [density, knownArtifactNames, runId, sessionId, staticGuide],
  );

  return (
    <div className={rootClassName}>
      <ReactMarkdown
        urlTransform={(url, key, node) => {
          if (node.tagName === 'a' && key === 'href') {
            if (url.startsWith(SANDBOX_PREFIX)) return url;
            const match = WORKSPACE_LINK.exec(url);
            if (match && match[1] === projectId && match[2] === sessionId) return SANDBOX_PREFIX + match[3];
          }
          return defaultUrlTransform(url);
        }}
        remarkPlugins={[remarkGfm, remarkMath]}
        rehypePlugins={[rehypeKatex]}
        components={markdownComponents}
        skipHtml={staticGuide}
        allowElement={(element) =>
          !['script', 'style'].includes(element.tagName) && !(staticGuide && element.tagName === 'img')
        }
      >
        {processedContent}
      </ReactMarkdown>
    </div>
  );
});
