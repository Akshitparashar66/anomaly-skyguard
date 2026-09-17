/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        // We'll keep navy for some old elements if needed but add our new light theme colors
        navy:   { 900: '#0b1220', 800: '#0f172a', 700: '#1e293b', 600: '#334155' },
        slate:  { 800: '#1e293b', 500: '#64748b', 400: '#94a3b8', 200: '#e2e8f0', 100: '#f1f5f9', 50: '#f8fafc' },
        teal:   { 700: '#0e7490', 600: '#0891b2' },
        amber:  { 700: '#b45309', 600: '#d97706' },
        danger: { 700: '#b91c1c', 600: '#c2410c' },
        healthy:{ 700: '#15803d', 600: '#16a34a' },
        // New accent colors
        accent: { 50: '#eff6ff', 100: '#dbeafe', 500: '#3b82f6', 600: '#2563eb' },
        surface: '#ffffff',
        background: '#f8fafc',
      },
      fontFamily: { sans: ['Inter', 'Segoe UI', 'system-ui', 'sans-serif'] },
      boxShadow: {
        'soft': '0 4px 20px -2px rgba(0, 0, 0, 0.05)',
      },
      borderRadius: {
        '2xl': '1rem',
        '3xl': '1.5rem',
      }
    },
  },
  plugins: [],
}
