import type { Config } from 'tailwindcss';

export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        app: '#F8FAFC',
        panel: '#FFFFFF',
        trace: '#F1F5F9',
        subtle: '#E2E8F0',
        primary: '#0F172A',
        secondary: '#475569',
        tertiary: '#94A3B8',
        brand: '#334155',
        success: '#166534',
        danger: '#991B1B',
      },
      fontFamily: {
        sans: [
          'Inter',
          '"PingFang SC"',
          '"Hiragino Sans GB"',
          '"Microsoft YaHei"',
          '"Noto Sans CJK SC"',
          '"Source Han Sans SC"',
          'ui-sans-serif',
          'system-ui',
          'sans-serif',
        ],
        mono: ['Fira Code', 'JetBrains Mono', 'Geist Mono', 'ui-monospace', 'monospace'],
      },
    },
  },
  plugins: [],
} satisfies Config;
