import hljs from 'highlight.js/lib/core';
import python from 'highlight.js/lib/languages/python';
import r from 'highlight.js/lib/languages/r';
import bash from 'highlight.js/lib/languages/bash';
import json from 'highlight.js/lib/languages/json';
import markdown from 'highlight.js/lib/languages/markdown';
import 'highlight.js/styles/github.css';

hljs.registerLanguage('python', python);
hljs.registerLanguage('r', r);
hljs.registerLanguage('bash', bash);
hljs.registerLanguage('json', json);
hljs.registerLanguage('markdown', markdown);

export type SupportedCodeLanguage = 'python' | 'r' | 'bash' | 'json' | 'markdown';

export interface HighlightedCodeResult {
  language: SupportedCodeLanguage | null;
  html: string;
  lines: string[];
}

const LANGUAGE_ALIASES: Record<string, SupportedCodeLanguage> = {
  py: 'python',
  python: 'python',
  python3: 'python',
  r: 'r',
  'r-base': 'r',
  rscript: 'r',
  rmd: 'r',
  sh: 'bash',
  bash: 'bash',
  shell: 'bash',
  zsh: 'bash',
  json: 'json',
  md: 'markdown',
  markdown: 'markdown',
};

const CODE_EXTENSIONS = new Set([
  'py',
  'r',
  'sh',
  'bash',
  'zsh',
  'json',
  'yaml',
  'yml',
  'toml',
  'sql',
]);

export function escapeHtml(input: string): string {
  return input
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

export function normalizeCodeLanguage(hint?: string | null): SupportedCodeLanguage | null {
  if (!hint || typeof hint !== 'string') return null;
  const cleaned = hint.trim().toLowerCase().replace(/^language-/, '');
  if (!cleaned) return null;
  if (cleaned in LANGUAGE_ALIASES) {
    return LANGUAGE_ALIASES[cleaned];
  }
  if (cleaned.includes('python')) return 'python';
  if (cleaned.includes('bash') || cleaned.includes('shell')) return 'bash';
  if (cleaned === 'r' || cleaned.startsWith('r-') || cleaned.endsWith('-r')) return 'r';
  return null;
}

export function extractFileExtension(filename?: string | null): string | null {
  if (!filename || typeof filename !== 'string') return null;
  const base = filename.trim().split('/').pop() ?? '';
  const dot = base.lastIndexOf('.');
  if (dot <= 0 || dot === base.length - 1) return null;
  return base.slice(dot + 1).toLowerCase();
}

export function detectLanguageFromFilename(filename?: string | null): SupportedCodeLanguage | null {
  const ext = extractFileExtension(filename);
  if (!ext) return null;
  return LANGUAGE_ALIASES[ext] ?? null;
}

export function isCodeFilename(filename?: string | null): boolean {
  const ext = extractFileExtension(filename);
  return ext !== null && CODE_EXTENSIONS.has(ext);
}

export function formatLanguageBadge(languageHint?: string | null, filename?: string | null): string {
  const detected = normalizeCodeLanguage(languageHint) ?? detectLanguageFromFilename(filename);
  if (detected) return detected.toUpperCase();
  const ext = extractFileExtension(filename);
  if (ext) return ext.toUpperCase();
  if (languageHint && languageHint.trim()) return languageHint.trim().toUpperCase();
  return 'CODE';
}

/**
 * Splits highlight.js HTML output into per-line HTML strings while keeping
 * multi-line `<span class="hljs-...">` tags properly closed and reopened on each line.
 */
export function splitHighlightedHtmlByLines(html: string): string[] {
  const normalized = html.replace(/\r\n/g, '\n');
  const openTags: string[] = [];
  const lines: string[] = [];
  let currentLine = '';

  const tokenRegex = /(<span\b[^>]*>|<\/span>|\n)/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;

  while ((match = tokenRegex.exec(normalized)) !== null) {
    if (match.index > lastIndex) {
      currentLine += normalized.slice(lastIndex, match.index);
    }
    const token = match[0];
    if (token === '\n') {
      currentLine += '</span>'.repeat(openTags.length);
      lines.push(currentLine);
      currentLine = openTags.join('');
    } else if (token === '</span>') {
      if (openTags.length > 0) {
        openTags.pop();
        currentLine += token;
      }
    } else {
      openTags.push(token);
      currentLine += token;
    }
    lastIndex = tokenRegex.lastIndex;
  }

  if (lastIndex < normalized.length) {
    currentLine += normalized.slice(lastIndex);
  }
  if (openTags.length > 0) {
    currentLine += '</span>'.repeat(openTags.length);
  }
  lines.push(currentLine);

  return lines;
}

export function highlightCode(
  code: string,
  languageHint?: string | null,
  filename?: string | null,
): HighlightedCodeResult {
  const safeCode = typeof code === 'string' ? code : '';
  const language = normalizeCodeLanguage(languageHint) ?? detectLanguageFromFilename(filename);

  if (language) {
    try {
      const highlighted = hljs.highlight(safeCode, { language, ignoreIllegals: true }).value;
      return {
        language,
        html: highlighted,
        lines: splitHighlightedHtmlByLines(highlighted),
      };
    } catch {
      // Fall through to safe plain-text escaping
    }
  }

  const escaped = escapeHtml(safeCode);
  return {
    language: null,
    html: escaped,
    lines: escaped.replace(/\r\n/g, '\n').split('\n'),
  };
}
