import type { Severity } from './theme'
import type { AlertRow } from './types'

export const SEVERITY_WEIGHT: Record<Severity, number> = {
  Critical: 4, High: 3, Suspicious: 2, Normal: 1,
}

/** USP 9: confidence x severity_weight, never raw recency. */
export function alertPriority(a: AlertRow): number {
  return (a.confidence ?? 0) * (SEVERITY_WEIGHT[a.severity] ?? 1)
}

export function sortByPriority(list: AlertRow[]): AlertRow[] {
  return [...list].sort((x, y) => {
    // A resolved Critical must never bury a live High.
    const openDiff = Number(y.status === 'open') - Number(x.status === 'open')
    if (openDiff !== 0) return openDiff
    return alertPriority(y) - alertPriority(x)
  })
}
