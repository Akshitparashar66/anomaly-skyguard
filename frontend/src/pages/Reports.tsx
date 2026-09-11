import { useCallback, useEffect, useState } from 'react'
import SeverityBadge from '../components/SeverityBadge'
import { api, type AlertFilters } from '../lib/api'
import { sortByPriority } from '../lib/priority'
import { causeLabel } from '../lib/theme'
import type { AlertRow } from '../lib/types'

const SEVERITIES = ['', 'Critical', 'High', 'Suspicious']
const STATUSES = ['', 'open', 'acknowledged', 'resolved', 'overridden']
const STATIONS = ['', 'DEL', 'JAI', 'CHD', 'BOM', 'PNQ', 'BHO', 'CCU', 'MAA']

function Select({ label, value, options, onChange }: {
  label: string; value: string; options: string[]; onChange: (v: string) => void
}) {
  return (
    <label className="flex items-center gap-1.5 text-[11px] text-slate-500">
      {label}
      <select value={value} onChange={(e) => onChange(e.target.value)}
        className="rounded border border-slate-200 px-2 py-1 text-xs text-navy-800">
        {options.map((o) => <option key={o} value={o}>{o || 'all'}</option>)}
      </select>
    </label>
  )
}

export default function Reports() {
  const [rows, setRows] = useState<AlertRow[]>([])
  const [filters, setFilters] = useState<AlertFilters>({})
  const [busy, setBusy] = useState<number | null>(null)
  const [overrideFor, setOverrideFor] = useState<number | null>(null)
  const [reasons, setReasons] = useState<string[]>([])
  const [err, setErr] = useState<string | null>(null)

  const load = useCallback(() => {
    api.alerts(filters).then(setRows).catch((e) => setErr(String(e)))
  }, [filters])

  useEffect(() => { load() }, [load])

  const openOverride = async (id: number) => {
    setErr(null)
    setOverrideFor(id)
    setReasons([])
    try {
      // Type-aware vocabulary is the server's decision, never the UI's: the
      // reason set follows the anomaly SHAPE, and the server rejects a reason
      // that does not belong to it.
      const opts = await api.overrideOptions(id)
      setReasons(opts.reasons)
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e))
    }
  }

  const submitOverride = async (id: number, reason: string) => {
    setBusy(id)
    try { await api.override(id, reason); setOverrideFor(null); load() }
    catch (e) { setErr(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(null) }
  }

  const acknowledge = async (id: number) => {
    setBusy(id)
    try { await api.acknowledge(id); load() }
    catch (e) { setErr(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(null) }
  }

  return (
    <div className="space-y-3 p-4">
      <div className="flex flex-wrap items-center gap-3">
        <Select label="Severity" value={filters.severity ?? ''} options={SEVERITIES}
          onChange={(v) => setFilters((f) => ({ ...f, severity: v || undefined }))} />
        <Select label="Station" value={filters.station ?? ''} options={STATIONS}
          onChange={(v) => setFilters((f) => ({ ...f, station: v || undefined }))} />
        <Select label="Status" value={filters.status ?? ''} options={STATUSES}
          onChange={(v) => setFilters((f) => ({ ...f, status: v || undefined }))} />
        <span className="text-[11px] text-slate-500">{rows.length} alerts</span>
        <a href={api.exportUrl(filters)}
           className="ml-auto rounded bg-teal-700 px-3 py-1.5 text-xs font-medium
                      text-slate-50 hover:bg-teal-600">
          Export CSV
        </a>
      </div>

      {err && <p className="text-[11px] text-danger-700">{err}</p>}

      <div className="overflow-x-auto rounded border border-slate-200 bg-white">
        <table className="w-full text-xs">
          <thead className="border-b border-slate-200 bg-slate-50 text-left
                            text-[11px] uppercase tracking-wide text-slate-500">
            <tr>
              {['Station', 'Severity', 'Shape', 'Verdict', 'Observed',
                'Expected', 'Score', 'Status', 'Actions'].map((h) =>
                <th key={h} className="whitespace-nowrap px-3 py-2 font-medium">{h}</th>)}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200">
            {sortByPriority(rows).map((a) => (
              <tr key={a.alert_id} className="align-top hover:bg-slate-50">
                <td className="px-3 py-2 font-medium text-navy-800">
                  {a.station_name ?? a.station_id}
                </td>
                <td className="px-3 py-2"><SeverityBadge severity={a.severity} /></td>
                <td className="px-3 py-2">
                  <span className="rounded bg-slate-200 px-1.5 py-0.5 text-[11px]
                                   font-medium text-navy-700">{a.alert_type}</span>
                </td>
                <td className="px-3 py-2 text-slate-500">{causeLabel(a.likely_cause)}</td>
                <td className="px-3 py-2 tabular-nums">
                  {a.observed_value ?? '--'}{' '}
                  <span className="text-slate-400">{a.parameter}</span>
                </td>
                <td className="px-3 py-2 tabular-nums text-slate-500">
                  {a.expected_range ?? '--'}
                </td>
                <td className="px-3 py-2 tabular-nums">{a.anomaly_score.toFixed(2)}</td>
                <td className="px-3 py-2">
                  <span className="text-slate-500">{a.status}</span>
                  {a.training_signal &&
                    <div className="text-[10px] text-slate-400">{a.training_signal}</div>}
                </td>
                <td className="px-3 py-2">
                  {a.status === 'overridden' || a.status === 'resolved' ? (
                    <span className="text-[11px] text-slate-400">closed</span>
                  ) : (
                    <div className="flex flex-col gap-1">
                      <button disabled={busy === a.alert_id || a.acknowledged}
                        onClick={() => acknowledge(a.alert_id)}
                        className="rounded border border-slate-200 px-2 py-1 text-[11px]
                                   hover:bg-slate-100 disabled:opacity-40">
                        {a.acknowledged ? 'Acknowledged' : 'Acknowledge'}
                      </button>
                      <button disabled={busy === a.alert_id}
                        onClick={() => openOverride(a.alert_id)}
                        className="rounded border border-slate-200 px-2 py-1 text-[11px]
                                   hover:bg-slate-100 disabled:opacity-40">
                        Override
                      </button>
                      {overrideFor === a.alert_id && (
                        <div className="mt-1 rounded border border-slate-200 bg-slate-50 p-1.5">
                          {reasons.length === 0 ? (
                            <p className="text-[10px] text-slate-500">loading&hellip;</p>
                          ) : reasons.map((r) => (
                            <button key={r} onClick={() => submitOverride(a.alert_id, r)}
                              className="block w-full rounded px-1.5 py-1 text-left
                                         text-[11px] text-navy-700 hover:bg-white">
                              {r}
                            </button>
                          ))}
                          <button onClick={() => setOverrideFor(null)}
                            className="mt-0.5 block w-full px-1.5 py-0.5 text-left
                                       text-[10px] text-slate-400 hover:underline">
                            cancel
                          </button>
                        </div>
                      )}
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {rows.length === 0 &&
          <p className="px-3 py-6 text-center text-xs text-slate-500">
            No alerts match these filters.
          </p>}
      </div>
    </div>
  )
}
