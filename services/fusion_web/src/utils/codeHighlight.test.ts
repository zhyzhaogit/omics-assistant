import { describe, expect, it } from 'vitest';
import {
  detectLanguageFromFilename,
  formatLanguageBadge,
  highlightCode,
  isCodeFilename,
  normalizeCodeLanguage,
  splitHighlightedHtmlByLines,
} from './codeHighlight';

describe('codeHighlight', () => {
  it('detects supported scientific languages from hints and filenames', () => {
    expect(normalizeCodeLanguage('python3')).toBe('python');
    expect(normalizeCodeLanguage('r-base')).toBe('r');
    expect(normalizeCodeLanguage('shell')).toBe('bash');
    expect(normalizeCodeLanguage('JSON')).toBe('json');
    expect(normalizeCodeLanguage('md')).toBe('markdown');
    expect(normalizeCodeLanguage('unknown-lang')).toBeNull();

    expect(detectLanguageFromFilename('scripts/run_deseq2.R')).toBe('r');
    expect(detectLanguageFromFilename('analysis.py')).toBe('python');
    expect(detectLanguageFromFilename('pipeline.sh')).toBe('bash');
    expect(detectLanguageFromFilename('metrics.json')).toBe('json');
    expect(detectLanguageFromFilename('README.md')).toBe('markdown');
    expect(detectLanguageFromFilename('counts.csv')).toBeNull();

    expect(isCodeFilename('script.py')).toBe(true);
    expect(isCodeFilename('script.R')).toBe(true);
    expect(isCodeFilename('run.sh')).toBe(true);
    expect(isCodeFilename('config.json')).toBe(true);
    expect(isCodeFilename('params.yaml')).toBe(true);
    expect(isCodeFilename('table.csv')).toBe(false);

    expect(formatLanguageBadge(undefined, 'run.R')).toBe('R');
    expect(formatLanguageBadge('bash', undefined)).toBe('BASH');
    expect(formatLanguageBadge(undefined, 'report.html')).toBe('HTML');
  });

  it('highlights python, R, bash, json, and markdown code with balanced per-line spans', () => {
    const pyCode = 'def run_deg(counts):\n    """multi-line\n    docstring"""\n    return len(counts)';
    const pyResult = highlightCode(pyCode, 'python');
    expect(pyResult.language).toBe('python');
    expect(pyResult.html).toContain('hljs-keyword');
    expect(pyResult.lines).toHaveLength(4);
    for (const line of pyResult.lines) {
      const opens = (line.match(/<span\b/g) ?? []).length;
      const closes = (line.match(/<\/span>/g) ?? []).length;
      expect(opens).toBe(closes);
    }

    const rResult = highlightCode('library(DESeq2)\nres <- results(dds)', null, 'deseq2.R');
    expect(rResult.language).toBe('r');
    expect(rResult.lines).toHaveLength(2);
    expect(rResult.html).toContain('hljs-');

    const bashResult = highlightCode('#!/usr/bin/env bash\necho "done"', 'bash');
    expect(bashResult.language).toBe('bash');
    expect(bashResult.lines).toHaveLength(2);
    expect(bashResult.html).toContain('hljs-');

    const jsonResult = highlightCode('{"padj": 0.05, "significant": true}', 'json');
    expect(jsonResult.language).toBe('json');
    expect(jsonResult.html).toContain('hljs-attr');

    const mdResult = highlightCode('# Title\n\n**bold** item', 'markdown');
    expect(mdResult.language).toBe('markdown');
    expect(mdResult.html).toContain('hljs-section');
  });

  it('escapes raw HTML/script payloads safely in both highlighted and fallback modes', () => {
    const xssPayload = 'x = "<script>alert(1)</script>"';
    const highlighted = highlightCode(xssPayload, 'python');
    expect(highlighted.html).not.toContain('<script>');
    expect(highlighted.html).toContain('&lt;script&gt;');

    const fallback = highlightCode('<img src=x onerror=alert(1)>', null, 'report.html');
    expect(fallback.language).toBeNull();
    expect(fallback.html).not.toContain('<img');
    expect(fallback.html).toContain('&lt;img');
  });

  it('balances nested spans across line breaks', () => {
    const lines = splitHighlightedHtmlByLines('<span class="hljs-string">"line1\n<span class="hljs-subst">line2</span>\nline3"</span>');
    expect(lines).toEqual([
      '<span class="hljs-string">"line1</span>',
      '<span class="hljs-string"><span class="hljs-subst">line2</span></span>',
      '<span class="hljs-string">line3"</span>',
    ]);
  });
});
