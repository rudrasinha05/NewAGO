import type { Config } from 'tailwindcss';

const config: Config = {
  darkMode: ['class', '[data-theme="dark"]'],
  content: [
    './src/**/*.{ts,tsx}',
    '../../packages/ui/src/**/*.{ts,tsx}',
  ],
  theme: {
    extend: {
      fontFamily: {
        sans: ['var(--font-sans)', 'Inter', 'system-ui', '-apple-system', 'sans-serif'],
        mono: ['var(--font-mono)', 'JetBrains Mono', 'ui-monospace', 'SFMono-Regular', 'monospace'],
      },
      colors: {
        ago: {
          bg: 'var(--ago-bg)',
          surface: 'var(--ago-surface)',
          elevated: 'var(--ago-elevated)',
          border: 'var(--ago-border)',
          ink: 'var(--ago-ink)',
          muted: 'var(--ago-muted)',
          subtle: 'var(--ago-subtle)',
          accent: 'var(--ago-accent)',
          running: 'var(--ago-running)',
          verified: 'var(--ago-verified)',
          warning: 'var(--ago-warning)',
        },
      },
    },
  },
  plugins: [],
};

export default config;
