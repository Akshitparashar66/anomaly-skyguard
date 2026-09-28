import { ISOLATED } from './stations'
import type { AlertRow, AlertType } from './types'

// Mirrors backend alerts.NON_FAULT_CAUSES: everything else asks for hands on
// the station. Needed because alerts pushed over the socket omit the flag.
const NON_FAULT = new Set([
  'POTENTIAL GENUINE METEOROLOGICAL EVENT', 'NORMAL', 'SUSPICIOUS - MONITOR',
])

export const WEATHER_EVENT = 'POTENTIAL GENUINE METEOROLOGICAL EVENT'

export function isSensorFault(a: AlertRow): boolean {
  return a.is_sensor_fault ?? !NON_FAULT.has(a.likely_cause)
}

/** Still actionable: acknowledged means seen, not dealt with. */
export function isLive(a: AlertRow): boolean {
  return a.status === 'open' || a.status === 'acknowledged'
}

const SHAPE: Record<AlertType, string> = {
  'Spike': 'Sudden spike',
  'Drift': 'Gradual drift',
  'Stuck': 'Flat-lined sensor',
  'Corruption': 'Out-of-range value',
  'Comm-failure': 'Transmission gap',
  'Regional-event': 'Regional pattern',
}

function crossScore(a: AlertRow): number | null {
  const c = a.contributions?.find((x) => x.channel === 'cross_sensor')
  if (c) return c.score
  for (const line of a.evidence) {
    const m = /cross-sensor (\d+(?:\.\d+)?)\)/.exec(line)
    if (m) return Number(m[1])
  }
  return null
}

/**
 * The alert's evidence as a few short tags for a card. The spatial tag is read
 * from the backend's own sentence rather than re-thresholded here: a neutral
 * 0.5 means "neighbours agreed" and "neighbours never reported" alike, and only
 * the engine knows which. Cross-sensor cut-offs are the RCA rule's own.
 */
export function evidenceTags(a: AlertRow): string[] {
  const tags = [SHAPE[a.alert_type] ?? a.alert_type]
  const text = a.evidence.join(' | ')
  const isolated = ISOLATED.has(a.station_id)

  if (isolated || /no cluster neighbours/.test(text)) tags.push('No neighbours')
  else if (/did NOT move with it/.test(text)) tags.push('Neighbours disagree')
  else if (/moved coherently/.test(text)) tags.push('Neighbours agree')
  else if (/spatial evidence unavailable/.test(text)) tags.push('No neighbour data')

  const c = crossScore(a)
  if (c != null) {
    const [hi, lo] = isolated ? [0.6, 0.35] : [0.5, 0.4]
    tags.push(c > hi ? 'Cross-sensor inconsistent'
      : c < lo ? 'Cross-sensor consistent' : 'Cross-sensor ambiguous')
  }
  return tags
}

/** Evidence lines worth reading as prose; the attribution line is bookkeeping. */
export function reasoningLines(evidence: string[]): string[] {
  return evidence
    .filter((e) => !/accounts for \d+% of the fused score/.test(e))
    .map((e) => e.charAt(0).toUpperCase() + e.slice(1))
}
