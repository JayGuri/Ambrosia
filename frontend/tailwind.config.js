/** @type {import('tailwindcss').Config} */
const v = (n) => `rgb(var(--${n}) / <alpha-value>)`
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      colors: {
        ink: { DEFAULT: v('ink'), 2: v('ink-2'), 3: v('ink-3') },
        line: v('line'),
        ivory: v('ivory'),
        mute: v('mute'),
        faint: v('faint'),
        gold: { DEFAULT: v('gold'), dim: v('gold-dim') },
        danger: v('sev-severe'),
        sev: {
          none: v('sev-none'),
          low: v('sev-low'),
          moderate: v('sev-moderate'),
          high: v('sev-high'),
          severe: v('sev-severe'),
        },
      },
      fontFamily: {
        display: ['"Cormorant Garamond"', 'Georgia', 'serif'],
        sans: ['"DM Sans"', 'system-ui', 'sans-serif'],
        mono: ['"JetBrains Mono"', 'ui-monospace', 'monospace'],
      },
    },
  },
  plugins: [],
}
