import typography from '@tailwindcss/typography';
/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  darkMode: 'class',
  theme: {
    extend: {
      fontFamily: {
        sans: ['"Plus Jakarta Sans"', 'system-ui', '-apple-system', 'sans-serif'],
        serif: ['"Fraunces"', 'Georgia', 'serif'],
        stat: ['"Barlow Condensed"', '"Plus Jakarta Sans"', 'sans-serif'],
        mono: ['"IBM Plex Mono"', 'ui-monospace', 'monospace'],
      },
      colors: {
        ink: {
          DEFAULT: '#0d1318',
          soft: '#3a4652',
          faint: '#5f6c79',
        },
        obsidian: {
          DEFAULT: '#0b1014',
          surface: '#121920',
          border: '#25313d',
        },
        paper: {
          DEFAULT: '#f6f5f0',
          card: '#ffffff',
          well: '#eceae2',
          line: '#d8d5cc',
          strong: '#b7b3a8',
        },
        signal: {
          DEFAULT: '#e63b1f',
          dark: '#c22b12',
          soft: '#fdece9',
        },
        accent: {
          DEFAULT: '#0f766e',
          soft: '#e6f4f2',
          dark: '#0a544e',
        },
        warn: {
          DEFAULT: '#b45309',
          soft: '#fef3c7',
        },
        ok: {
          DEFAULT: '#15803d',
          soft: '#dcfce7',
        },
      },
      boxShadow: {
        card: '0 1px 2px rgba(13, 19, 24, 0.05), 0 8px 24px -8px rgba(13, 19, 24, 0.08)',
        elevated: '0 12px 32px -8px rgba(13, 19, 24, 0.16), 0 2px 6px rgba(13, 19, 24, 0.06)',
        plate: '4px 4px 0px #0d1318',
      },
      maxWidth: { prose: '70ch' },
    },
  },
  plugins: [typography],
};
