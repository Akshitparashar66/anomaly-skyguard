import { sortByPriority } from '../lib/priority'
import { causeLabel } from '../lib/theme'
import type { AlertRow } from '../lib/types'
import SeverityBadge from './SeverityBadge'

export default function AlertPanel({ alerts, selected, onSelect }: {
  alerts: AlertRow[]
  selected: string | null
  onSelect: (stationId: string) => void
}) {
  const open = sortByPriority(alerts.filter((a) => a.status === 'open'))

  return (
    <div className="flex h-full flex-col rounded border border-slate-200 bg-white">
      <div className="flex items-baseline justify-between border-b border-slate-200 px-3 py-2">
        <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
          Live alerts
        </h2>
        <span className="text-[11px] text-slate-500">
          ordered by confidence &times; severity
        </span>
      </div>

      {open.length === 0 ? (
        <p className="px-3 py-6 text-center text-xs text-slate-500">
          No open alerts. All 8 stations reporting normally.
        </p>
      ) : (
        <ul className="min-h-0 flex-1 divide-y divide-slate-200 overflow-auto">
          {open.map((a) => (
            <li key={a.alert_id}>
              <button
                onClick={() => onSelect(a.station_id)}
                className={`w-full px-3 py-2 text-left transition-colors hover:bg-slate-50
                  ${selected === a.station_id ? 'bg-teal-700/5' : ''}`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-medium text-navy-800">
                    {a.station_name ?? a.station_id}
                  </span>
                  <SeverityBadge severity={a.severity} />
                </div>
                <div className="mt-0.5 text-xs text-slate-500">
                  {causeLabel(a.likely_cause)}
                </div>
                <div className="mt-1 flex items-center gap-2 text-[11px] text-slate-500">
                  <span className="rounded bg-slate-200 px-1.5 py-0.5 font-medium
                                   text-navy-700">
                    {a.alert_type}
                  </span>
                  <span className="tabular-nums">
                    {a.parameter} {a.observed_value ?? '--'}
                  </span>
                  {a.change && <span className="tabular-nums">{a.change}</span>}
                  <span className="ml-auto tabular-nums">
                    score {a.anomaly_score.toFixed(2)}
                  </span>
                </div>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
