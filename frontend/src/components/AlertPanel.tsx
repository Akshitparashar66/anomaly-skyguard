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
    <div className="flex h-full flex-col">
      <div className="flex items-baseline justify-between border-b border-slate-100 pb-4 mb-4">
        <h2 className="text-lg font-bold text-slate-800">
          Live Alerts
        </h2>
        <span className="text-[11px] font-medium text-slate-400">
          ORDERED BY PRIORITY
        </span>
      </div>

      {open.length === 0 ? (
        <div className="flex h-full items-center justify-center">
          <p className="text-center text-sm font-medium text-slate-400">
            No open alerts. All stations reporting normally.
          </p>
        </div>
      ) : (
        <ul className="-mx-2 flex-1 space-y-2 overflow-auto pr-2">
          {open.map((a) => (
            <li key={a.alert_id}>
              <button
                onClick={() => onSelect(a.station_id)}
                className={`w-full rounded-2xl px-4 py-3 text-left transition-all hover:bg-slate-50
                  ${selected === a.station_id ? 'bg-accent-50 ring-1 ring-accent-100' : 'border border-slate-100'}`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className={`text-sm font-semibold ${selected === a.station_id ? 'text-accent-600' : 'text-slate-800'}`}>
                    {a.station_name ?? a.station_id}
                  </span>
                  <SeverityBadge severity={a.severity} />
                </div>
                <div className="mt-1 text-xs font-medium text-slate-500">
                  {causeLabel(a.likely_cause)}
                </div>
                <div className="mt-3 flex items-center gap-2 text-[11px] text-slate-500">
                  <span className="rounded bg-slate-100 px-2 py-1 font-semibold text-slate-700">
                    {a.alert_type}
                  </span>
                  <span className="font-medium tabular-nums">
                    {a.parameter} {a.observed_value ?? '--'}
                  </span>
                  {a.change && <span className="font-medium tabular-nums">{a.change}</span>}
                  <span className="ml-auto font-medium tabular-nums text-slate-400">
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
