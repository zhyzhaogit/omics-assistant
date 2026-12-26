import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import test from 'node:test';

// Run after vite build to verify the shipped asset against the installed packages.
test('bundled fonts, styles and scripts include their full license texts', () => {
  const read = (path) => readFileSync(new URL(path, import.meta.url), 'utf8').trim();
  const notices = read('./dist/assets/THIRD_PARTY_NOTICES.txt');
  const sections = notices.split('\n## ').slice(1);
  for (const section of sections) {
    assert.ok(section.trim().includes('\n'), `Empty notice for ${section}`);
  }
  for (const name of [
    '@fontsource/inter',
    '@fontsource/newsreader',
    '@fontsource/jetbrains-mono',
    'katex',
    'highlight.js',
    'lucide-react',
    'react',
    'react-dom',
    'tailwindcss',
  ]) {
    const { version } = JSON.parse(read(`./node_modules/${name}/package.json`));
    const license = read(`./node_modules/${name}/LICENSE`);
    const section = sections.find((entry) => entry.startsWith(`${name} - ${version} `));
    assert.ok(license && section?.includes(license), `Missing license for ${name}@${version}`);
  }
  const mit = read('./node_modules/tailwindcss/LICENSE').split('Tailwind Labs, Inc.')[1].trim();
  for (const name of ['remark-math', 'rehype-katex']) {
    const section = sections.find((entry) => entry.startsWith(`${name} - `));
    assert.ok(read(`./node_modules/${name}/readme.md`).includes('[MIT][license] © [Junyoung Choi]'));
    assert.ok(section?.includes('Junyoung Choi') && section.includes(mit), name);
  }
  const fonts = sections.find((entry) => entry.startsWith('KaTeX fonts'));
  assert.ok(fonts?.includes('Design Science, Inc.') && fonts.includes('Khan Academy'));
  const ofl = read('./node_modules/@fontsource/inter/LICENSE').split('PREAMBLE')[1].trim();
  assert.ok(fonts.includes('SIL OPEN FONT LICENSE Version 1.1') && fonts.includes(ofl));
  const assets = readdirSync(new URL('./dist/assets/', import.meta.url));
  const katexFonts = assets.filter((file) => file.startsWith('KaTeX_'));
  assert.ok(katexFonts.length > 0);
  for (const file of katexFonts) {
    assert.ok(fonts.includes(file.split('-')[0]), file);
  }
});
