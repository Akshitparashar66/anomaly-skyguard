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

/** Backend verdicts are SHOUTED. Render them as sentence case. */
export function causeLabel(cause: string): string {
  if (!cause) return ''
  const lower = cause.toLowerCase()
  return lower.charAt(0).toUpperCase() + lower.slice(1)
}
