export type SupportedCodeLanguage = 'python' | 'r' | 'bash' | 'json' | 'markdown';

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
