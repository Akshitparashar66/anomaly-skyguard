/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        navy:   { 900: '#0b1220', 800: '#0f172a', 700: '#1e293b', 600: '#334155' },
        slate:  { 500: '#64748b', 400: '#94a3b8', 200: '#e2e8f0', 50: '#f8fafc' },
        teal:   { 700: '#0e7490', 600: '#0891b2' },
        amber:  { 700: '#b45309', 600: '#d97706' },
        danger: { 700: '#b91c1c', 600: '#c2410c' },
        healthy:{ 700: '#15803d', 600: '#16a34a' },
      },
      fontFamily: { sans: ['Inter', 'Segoe UI', 'system-ui', 'sans-serif'] },
    },
  },
  plugins: [],
}
