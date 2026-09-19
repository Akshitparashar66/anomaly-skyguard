import type { Severity } from './theme'
import type { AlertRow } from './types'

export const SEVERITY_WEIGHT: Record<Severity, number> = {
  Critical: 4, High: 3, Suspicious: 2, Normal: 1,
}

/** USP 9: confidence x severity_weight, never raw recency. */
export function alertPriority(a: AlertRow): number {
  return (a.confidence ?? 0) * (SEVERITY_WEIGHT[a.severity] ?? 1)
}

/** Still actionable: an acknowledged alert has been seen, not dealt with, and
 *  the operator can still override it. Ranking it with the closed rows sinks it
 *  below every resolved Critical, which is where actionable work goes missing. */
function isLive(a: AlertRow): boolean {
  return a.status === 'open' || a.status === 'acknowledged'
}

export function sortByPriority(list: AlertRow[]): AlertRow[] {
  return [...list].sort((x, y) => {
    // A resolved Critical must never bury a live High.
    const liveDiff = Number(isLive(y)) - Number(isLive(x))
    if (liveDiff !== 0) return liveDiff
    return alertPriority(y) - alertPriority(x)
  })
}
