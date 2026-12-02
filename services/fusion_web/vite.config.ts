import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const apiTarget = process.env.VITE_BIOMNI_API_TARGET ?? 'http://127.0.0.1:8002';

export default defineConfig({
  base: '/app/',
  plugins: [react()],
  build: {
    rollupOptions: {
      output: {
        manualChunks: {
          'react-vendor': ['react', 'react-dom', 'zustand'],
          'markdown-katex': ['react-markdown', 'remark-gfm', 'remark-math', 'rehype-katex', 'katex'],
          icons: ['lucide-react'],
        },
      },
    },
  },
  server: {
    port: 5173,
    proxy: {
      '/auth': apiTarget,
      '/chat': apiTarget,
      '/projects': apiTarget,
      '/health': apiTarget,
      '/replay': apiTarget,
    },
  },
});
