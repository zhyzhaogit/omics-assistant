import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const apiTarget = process.env.VITE_BIOMNI_API_TARGET ?? 'http://127.0.0.1:8002';

export default defineConfig({
  base: '/app/',
  plugins: [react()],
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
