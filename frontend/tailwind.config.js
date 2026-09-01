/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      colors: {
        'forest-primary': '#166534',
        'forest-dark': '#14532D',
        'forest-deep': '#052E16',
        'forest-bg': '#F4FBF5',
        'forest-card': '#FFFFFF',
        'forest-soft': '#DCFCE7',
        'forest-border': '#D1D5DB',
        'forest-text': '#1F2937',
        'forest-muted': '#6B7280',
        forest: {
          primary: '#166534',
          dark: '#14532D',
          deep: '#052E16',
          bg: '#F4FBF5',
          card: '#FFFFFF',
          soft: '#DCFCE7',
          border: '#D1D5DB',
          text: '#1F2937',
          muted: '#6B7280',
        },
        base: '#F4FBF5',      // Light Forest Background
        panel: '#FFFFFF',     // Card Background
        panel2: '#DCFCE7',    // Soft Green hover / secondary card
        line: '#D1D5DB',      // Border
        ash: '#6B7280',       // Secondary Text
        ink: '#1F2937',       // Primary Text
        risk: {
          low: '#22C55E',
          medium: '#EAB308',
          moderate: '#EAB308',
          high: '#F97316',
          critical: '#EF4444',
          unknown: '#9CA3AF',
        },
      },
      fontFamily: {
        display: ['"Archivo"', 'sans-serif'],
        body: ['"Inter"', 'sans-serif'],
        mono: ['"JetBrains Mono"', 'monospace'],
      },
    },
  },
  plugins: [],
}
