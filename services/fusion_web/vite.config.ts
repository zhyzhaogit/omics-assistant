import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  base: '/app/',
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/auth': 'http://127.0.0.1:8002',
      '/chat': 'http://127.0.0.1:8002',
      '/projects': 'http://127.0.0.1:8002',
      '/health': 'http://127.0.0.1:8002',
      '/replay': 'http://127.0.0.1:8002',
    },
  },
});
