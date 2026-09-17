import type { AlertRow, StationLive } from '../lib/types'

/** Steady state on clean data is ~91% Normal. Until the rolling window fills,
 *  scores are computed against a window too short to hold a diurnal cycle, so
 *  say so rather than showing a wall of amber nobody can act on. The backend
 *  flags this per station and suppresses alerts while it lasts. */

function Card({ label, value, hint }:
  { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-3xl bg-surface p-6 shadow-soft transition-transform hover:-translate-y-1 hover:shadow-lg">
      <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">{label}</div>
      <div className="mt-3 text-3xl font-bold tabular-nums text-slate-800">{value}</div>
      {hint && <div className="mt-2 text-[11px] font-medium text-slate-500">{hint}</div>}
    </div>
  )
}

export default function KpiCards({ stations, alerts, tick, connected }: {
  stations: StationLive[]; alerts: AlertRow[]; tick: number; connected: boolean
}) {
  const warming = stations.some((s) => s.warming_up)
  const open = alerts.filter((a) => a.status === 'open')
  const critical = open.filter((a) => a.severity === 'Critical' || a.severity === 'High')
  const events = open.filter(
    (a) => a.likely_cause === 'POTENTIAL GENUINE METEOROLOGICAL EVENT').length
  const faults = open.length - events

  return (
    <div className="grid grid-cols-2 gap-6 xl:grid-cols-4">
      <Card label="Stations reporting"
            value={`${stations.length} / 8`}
            hint={connected ? `tick ${tick}` : 'disconnected'} />
      <Card label="Open alerts" value={String(open.length)}
            hint={warming ? 'warming up - baseline still filling'
                          : `${critical.length} high or critical`} />
      <Card label="Suspected sensor faults" value={String(faults)}
            hint="dispatch-worthy" />
      <Card label="Weather events" value={String(events)}
            hint="no maintenance needed" />
    </div>
  )
}
