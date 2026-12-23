import hljs from 'highlight.js/lib/core';
import python from 'highlight.js/lib/languages/python';
import r from 'highlight.js/lib/languages/r';
import bash from 'highlight.js/lib/languages/bash';
import json from 'highlight.js/lib/languages/json';
import markdown from 'highlight.js/lib/languages/markdown';
import 'highlight.js/styles/github.css';
import {
  detectLanguageFromFilename,
  escapeHtml,
  extractFileExtension,
  formatLanguageBadge,
  isCodeFilename,
  normalizeCodeLanguage,
  type SupportedCodeLanguage,
} from './codeLanguage';

hljs.registerLanguage('python', python);
hljs.registerLanguage('r', r);
hljs.registerLanguage('bash', bash);
hljs.registerLanguage('json', json);
hljs.registerLanguage('markdown', markdown);

export {
  detectLanguageFromFilename,
  escapeHtml,
  extractFileExtension,
  formatLanguageBadge,
  isCodeFilename,
  normalizeCodeLanguage,
  type SupportedCodeLanguage,
};

export interface HighlightedCodeResult {
  language: SupportedCodeLanguage | null;
  html: string;
  lines: string[];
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
