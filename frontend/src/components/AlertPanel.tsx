import { useState } from 'react'
import { Check } from 'lucide-react'
import { api } from '../lib/api'
import { evidenceTags, isLive } from '../lib/evidence'
import { sortByPriority } from '../lib/priority'
import { feedAgo, formatFeedTime, formatValue, PARAM_LABEL } from '../lib/stations'
import { causeLabel, severityStyle } from '../lib/theme'
import type { AlertRow } from '../lib/types'
import SeverityBadge from './SeverityBadge'

/** "+2.2hPa" -> "+2.2": the unit is already printed beside the value. */
function bareChange(change: string): string {
  return change.replace(/[^\d.]+$/, '')
}

export default function AlertPanel({ alerts, selected, onSelect, now = null }: {
  alerts: AlertRow[]
  selected: string | null
  onSelect: (stationId: string) => void
  /** The feed's current timestamp, for "N h ago". */
  now?: string | null
}) {
  // Acknowledged alerts stay listed -- seen is not dealt with, and they can
  // still be overridden -- but sink below anything nobody has looked at yet.
  const live = sortByPriority(alerts.filter(isLive))
    .sort((a, b) => Number(a.acknowledged) - Number(b.acknowledged))
  const [busy, setBusy] = useState<number | null>(null)
  const [overrideFor, setOverrideFor] = useState<number | null>(null)
  const [reasons, setReasons] = useState<string[]>([])
  const [err, setErr] = useState<string | null>(null)

  // Nothing here refetches. Both endpoints re-broadcast the alert they changed
  // over /live, and the reducer merges by alert_id, so the card updates on the
  // socket message rather than on a reply this component waited for.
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

  if (live.length === 0) {
    return (
      <div className="flex h-full items-center justify-center px-6">
        <p className="text-center text-sm text-slate-400">
          No open alerts. All stations reporting normally.
        </p>
      </div>
    )
  }

  return (
    <div className="flex h-full flex-col">
      {err && <p className="mb-2 text-xs font-medium text-red-600">{err}</p>}
      <ul className="-mr-2 flex-1 space-y-3 overflow-auto pr-2">
        {live.map((a) => {
          const st = severityStyle(a.severity)
          const when = feedAgo(a.timestamp, now)
          const isSel = selected === a.station_id
          return (
            <li key={a.alert_id}
              className={`rounded-xl border border-l-[3px] ${st.edge} transition-shadow
                ${a.acknowledged ? 'border-slate-200 bg-white' : st.card}
                ${isSel ? 'shadow-md ring-2 ring-blue-500/30' : ''}`}>
              <button onClick={() => onSelect(a.station_id)} className="w-full px-4 pt-3.5 text-left">
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-start gap-2.5">
                    <span className="mt-1 grid h-4 w-4 shrink-0 place-items-center rounded-full border-2"
                          style={{ borderColor: st.hex }}>
                      <span className="h-1.5 w-1.5 rounded-full" style={{ background: st.hex }} />
                    </span>
                    <div>
                      <div className="text-[15px] font-bold leading-tight text-slate-900">
                        {a.station_name ?? a.station_id}
                      </div>
                      <div className="mt-0.5 text-xs text-slate-500" title={`Feed time ${formatFeedTime(a.timestamp, true)}`}>
                        {a.station_id}{when ? ` · ${when}` : ''}
                      </div>
                    </div>
                  </div>
                  <SeverityBadge severity={a.severity} variant="solid" />
                </div>

                <div className="mt-2.5 flex flex-wrap items-center gap-2">
                  <span className="text-[13.5px] font-semibold text-slate-800">{causeLabel(a.likely_cause)}</span>
                  <span className="rounded bg-slate-900/5 px-1.5 py-0.5 text-[11px] font-medium text-slate-600">
                    {a.alert_type.replace('-', ' ')}
                  </span>
                </div>

                <dl className="mt-2 grid grid-cols-[7.5rem_1fr] gap-y-1 text-[12.5px]">
                  <dt className="text-slate-500">{PARAM_LABEL[a.parameter]}</dt>
                  <dd className="font-semibold tabular-nums text-slate-800">
                    {formatValue(a.parameter, a.observed_value)}
                    {a.change && <span className="ml-1.5 font-medium text-red-600">({bareChange(a.change)})</span>}
                  </dd>
                  <dt className="text-slate-500">Anomaly score</dt>
                  <dd className="font-semibold tabular-nums text-slate-800">{a.anomaly_score.toFixed(2)}</dd>
                </dl>

                <p className="mt-2 text-[12px] leading-snug text-slate-600" title={a.evidence.join('\n')}>
                  <span className="font-semibold text-slate-700">Evidence: </span>
                  {evidenceTags(a).join(' · ')}
                </p>
              </button>

              {/* Siblings of the card button, not children of it -- a button
                  inside a button is invalid and the browser drops the inner
                  one's click. */}
              <div className="flex items-center gap-2 px-4 pb-3.5 pt-3">
                <button disabled={busy === a.alert_id || a.acknowledged}
                  onClick={() => acknowledge(a.alert_id)}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-4 py-1.5 text-[13px] font-semibold
                    ${a.acknowledged ? 'bg-slate-100 text-slate-500'
                                     : 'bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-50'}`}>
                  {a.acknowledged && <Check size={14} />}
                  {a.acknowledged ? 'Acknowledged' : 'Acknowledge'}
                </button>
                <button disabled={busy === a.alert_id}
                  onClick={() => (overrideFor === a.alert_id ? setOverrideFor(null) : openOverride(a.alert_id))}
                  className="rounded-lg border border-slate-300 bg-white px-4 py-1.5 text-[13px]
                             font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">
                  Override
                </button>
              </div>

              {overrideFor === a.alert_id && (
                <div className="mx-4 mb-3.5 rounded-lg border border-slate-200 bg-white p-1.5">
                  <p className="px-2 pb-1 pt-0.5 text-[11px] font-medium text-slate-500">Close this alert as:</p>
                  {reasons.length === 0 ? (
                    <p className="px-2 py-1 text-xs text-slate-500">loading&hellip;</p>
                  ) : reasons.map((r) => (
                    <button key={r} onClick={() => submitOverride(a.alert_id, r)}
                      className="block w-full rounded-md px-2 py-1.5 text-left text-[12.5px]
                                 font-medium text-slate-700 hover:bg-slate-100">
                      {r}
                    </button>
                  ))}
                  <button onClick={() => setOverrideFor(null)}
                    className="mt-0.5 block w-full px-2 py-1 text-left text-[11px] text-slate-400 hover:underline">
                    cancel
                  </button>
                </div>
              )}
            </li>
          )
        })}
      </ul>
    </div>
  )
}
