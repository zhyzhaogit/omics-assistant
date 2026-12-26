import { readFileSync } from 'node:fs';
import { defineConfig, type Plugin } from 'vite';
import react from '@vitejs/plugin-react';

const apiTarget = process.env.VITE_BIOMNI_API_TARGET ?? 'http://127.0.0.1:8002';
const noticesFile = 'assets/THIRD_PARTY_NOTICES.txt';

function readDependency(path: string) {
  return readFileSync(new URL(`./node_modules/${path}`, import.meta.url), 'utf8').trim();
}

function licenseBody(text: string, marker: string) {
  const start = text.indexOf(marker);
  if (start < 0) throw new Error(`Missing license text starting with "${marker}"`);
  return text.slice(start);
}

const completeNotices: Plugin = {
  name: 'complete-third-party-notices',
  apply: 'build',
  generateBundle: {
    order: 'post',
    handler(_, bundle) {
      const notices = bundle[noticesFile];
      if (notices?.type !== 'asset' || typeof notices.source !== 'string') {
        throw new Error(`Missing Vite license report: ${noticesFile}`);
      }

      // Tailwind emits CSS through PostCSS, outside Vite's JS module graph.
      const tailwind = readDependency('tailwindcss/LICENSE');
      const { version } = JSON.parse(readDependency('tailwindcss/package.json'));
      notices.source += `\n## tailwindcss - ${version} (MIT)\n\n${tailwind}\n`;

      // Both packages credit Junyoung Choi in their READMEs but omit the MIT text.
      const mit = licenseBody(tailwind, 'Permission is hereby granted');
      notices.source = notices.source.replace(
        /^(## (?:rehype-katex|remark-math) - \S+ \(MIT\))\n(?=\n## )/gm,
        `$1\n\nCopyright (c) Junyoung Choi\n\n${mit}\n`,
      );

      // KaTeX's TTF name records specify OFL 1.1 separately from the JS MIT license.
      const families = new Set<string>();
      for (const file of Object.keys(bundle)) {
        const family = file.match(/\/(KaTeX_\w+)-.*\.ttf$/)?.[1];
        if (family) families.add(family);
      }
      if (!families.size) throw new Error('Missing KaTeX font families');
      const inter = readDependency('@fontsource/inter/LICENSE');
      const ofl = licenseBody(inter, 'SIL OPEN FONT LICENSE Version 1.1');
      notices.source += `
## KaTeX fonts (OFL-1.1)

Copyright (c) 2009-2010, Design Science, Inc. (<www.mathjax.org>)
Copyright (c) 2014-2018 Khan Academy (<www.khanacademy.org>),
with Reserved Font Names ${[...families].sort().join(', ')}.

${ofl}
`;
    },
  },
};

export default defineConfig({
  base: '/app/',
  plugins: [react(), completeNotices],
  build: {
    license: { fileName: noticesFile },
    rollupOptions: {
      output: {
        manualChunks: {
          'react-vendor': ['react', 'react-dom', 'react-dom/client', 'react-router-dom', 'zustand'],
          'markdown-katex': ['react-markdown', 'remark-gfm', 'remark-math', 'rehype-katex', 'katex'],
          icons: ['lucide-react'],
        },
      },
    },
  },
  server: {
    port: 5173,
    proxy: {
      '/api/v1': apiTarget,
      '/health': apiTarget,
      '/replay': apiTarget,
    },
  },
});
