import { useState } from 'react'
import { api } from '../lib/api'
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
  const [busy, setBusy] = useState<number | null>(null)
  const [overrideFor, setOverrideFor] = useState<number | null>(null)
  const [reasons, setReasons] = useState<string[]>([])
  const [err, setErr] = useState<string | null>(null)

  // Nothing here refetches. Both endpoints re-broadcast the alert they changed
  // over /live, and the reducer merges by alert_id, so the row leaves the panel
  // on the socket message rather than on a reply this component waited for.
  const acknowledge = async (id: number) => {
    setBusy(id)
    setErr(null)
    try { await api.acknowledge(id) }
    catch (e) { setErr(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(null) }
  }

  const openOverride = async (id: number) => {
    setErr(null)
    setOverrideFor(id)
    setReasons([])
    try {
      // The reason vocabulary follows the anomaly SHAPE and the server rejects
      // one that does not belong to it, so the list is asked for rather than
      // hardcoded here.
      const opts = await api.overrideOptions(id)
      setReasons(opts.reasons)
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e))
    }
  }

  const submitOverride = async (id: number, reason: string) => {
    setBusy(id)
    try { await api.override(id, reason); setOverrideFor(null) }
    catch (e) { setErr(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(null) }
  }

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

      {err && <p className="mb-2 text-[11px] font-medium text-danger-700">{err}</p>}

      {open.length === 0 ? (
        <div className="flex h-full items-center justify-center">
          <p className="text-center text-sm font-medium text-slate-400">
            No open alerts. All stations reporting normally.
          </p>
        </div>
      ) : (
        <ul className="-mx-2 flex-1 space-y-2 overflow-auto pr-2">
          {open.map((a) => (
            <li key={a.alert_id}
              className={`rounded-2xl transition-all
                ${selected === a.station_id ? 'bg-accent-50 ring-1 ring-accent-100' : 'border border-slate-100'}`}
            >
              <button
                onClick={() => onSelect(a.station_id)}
                className="w-full rounded-t-2xl px-4 pt-3 pb-2 text-left"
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

              {/* Siblings of the row button, not children of it -- a button
                  inside a button is invalid and the browser drops the inner
                  one's click. */}
              <div className="flex items-center gap-2 px-4 pb-3">
                <button disabled={busy === a.alert_id || a.acknowledged}
                  onClick={() => acknowledge(a.alert_id)}
                  className="rounded-lg border border-slate-200 bg-white px-2.5 py-1
                             text-[11px] font-semibold text-slate-600
                             hover:bg-slate-50 disabled:opacity-40">
                  {a.acknowledged ? 'Acknowledged' : 'Acknowledge'}
                </button>
                <button disabled={busy === a.alert_id}
                  onClick={() => openOverride(a.alert_id)}
                  className="rounded-lg border border-slate-200 bg-white px-2.5 py-1
                             text-[11px] font-semibold text-slate-600
                             hover:bg-slate-50 disabled:opacity-40">
                  Override
                </button>
              </div>

              {overrideFor === a.alert_id && (
                <div className="mx-4 mb-3 rounded-xl border border-slate-200 bg-slate-50 p-2">
                  {reasons.length === 0 ? (
                    <p className="text-[10px] font-medium text-slate-500">loading&hellip;</p>
                  ) : reasons.map((r) => (
                    <button key={r} onClick={() => submitOverride(a.alert_id, r)}
                      className="block w-full rounded-lg px-2 py-1 text-left text-[11px]
                                 font-medium text-slate-700 hover:bg-white">
                      {r}
                    </button>
                  ))}
                  <button onClick={() => setOverrideFor(null)}
                    className="mt-0.5 block w-full px-2 py-0.5 text-left text-[10px]
                               font-medium text-slate-400 hover:underline">
                    cancel
                  </button>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
