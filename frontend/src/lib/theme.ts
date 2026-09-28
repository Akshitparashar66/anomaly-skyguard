export type Severity = 'Normal' | 'Suspicious' | 'High' | 'Critical'

export const SEVERITY_ORDER: Severity[] = ['Normal', 'Suspicious', 'High', 'Critical']

type Tone = { bg: string; text: string; dot: string }

const TONES: Record<Severity, Tone> = {
  Normal:     { bg: 'bg-healthy-700/10', text: 'text-healthy-700', dot: 'bg-healthy-700' },
  Suspicious: { bg: 'bg-amber-600/10',   text: 'text-amber-700',   dot: 'bg-amber-600' },
  High:       { bg: 'bg-danger-600/10',  text: 'text-danger-600',  dot: 'bg-danger-600' },
  Critical:   { bg: 'bg-danger-700/10',  text: 'text-danger-700',  dot: 'bg-danger-700' },
}

export function severityColor(s: Severity): Tone {
  return TONES[s] ?? TONES.Normal
}

type Style = {
  hex: string; solid: string; soft: string; card: string; edge: string; text: string
}

// Full class strings, not assembled ones, so Tailwind's scanner can see them.
const STYLES: Record<Severity, Style> = {
  Normal: {
    hex: '#16a34a', solid: 'bg-green-600 text-white',
    soft: 'bg-green-50 text-green-700 ring-green-200',
    card: 'border-slate-200 bg-white', edge: 'border-l-green-500', text: 'text-green-700',
  },
  Suspicious: {
    hex: '#f59e0b', solid: 'bg-amber-500 text-white',
    soft: 'bg-amber-50 text-amber-700 ring-amber-200',
    card: 'border-amber-200 bg-amber-50/70', edge: 'border-l-amber-500', text: 'text-amber-600',
  },
  High: {
    hex: '#f97316', solid: 'bg-orange-500 text-white',
    soft: 'bg-orange-50 text-orange-700 ring-orange-200',
    card: 'border-orange-200 bg-orange-50/70', edge: 'border-l-orange-500', text: 'text-orange-600',
  },
  Critical: {
    hex: '#dc2626', solid: 'bg-red-600 text-white',
    soft: 'bg-red-50 text-red-700 ring-red-200',
    card: 'border-red-200 bg-red-50/70', edge: 'border-l-red-500', text: 'text-red-600',
  },
}

export const NO_DATA_HEX = '#94a3b8'

export function severityStyle(s: Severity): Style {
  return STYLES[s] ?? STYLES.Normal
}

export const MAP_LEGEND: [string, string][] = [
  ...SEVERITY_ORDER.map((s): [string, string] => [s, STYLES[s].hex]),
  ['No data', NO_DATA_HEX],
]

/** Backend verdicts are SHOUTED. Render them as sentence case. */
export function causeLabel(cause: string): string {
  if (!cause) return ''
  const lower = cause.toLowerCase()
  return lower.charAt(0).toUpperCase() + lower.slice(1)
}
