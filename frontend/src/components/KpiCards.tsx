import type { AlertRow, StationLive } from '../lib/types'

/** Steady state on clean data is ~91% Normal. Before the 24-reading rolling
 *  window fills, everything reads Suspicious -- say so instead of showing a
 *  wall of amber the operator cannot act on. */
const WARMUP_TICKS = 30

function Card({ label, value, hint }:
  { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded border border-slate-200 bg-white px-4 py-3">
      <div className="text-[11px] uppercase tracking-wide text-slate-500">{label}</div>
      <div className="mt-1 text-2xl font-semibold tabular-nums text-navy-800">{value}</div>
      {hint && <div className="mt-0.5 text-[11px] text-slate-500">{hint}</div>}
    </div>
  )
}

export default function KpiCards({ stations, alerts, tick, connected }: {
  stations: StationLive[]; alerts: AlertRow[]; tick: number; connected: boolean
}) {
  const warming = tick > 0 && tick < WARMUP_TICKS
  const open = alerts.filter((a) => a.status === 'open')
  const critical = open.filter((a) => a.severity === 'Critical' || a.severity === 'High')
  const events = open.filter(
    (a) => a.likely_cause === 'POTENTIAL GENUINE METEOROLOGICAL EVENT').length
  const faults = open.length - events

  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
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
