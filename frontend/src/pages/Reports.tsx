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
    <label className="flex items-center gap-2 text-sm text-slate-600">
      {label}
      <select value={value} onChange={(e) => onChange(e.target.value)}
        className="h-9 rounded-lg border border-slate-200 bg-white px-2.5 text-sm text-slate-800">
        {options.map((o) => <option key={o} value={o}>{o || 'all'}</option>)}
      </select>
    </label>
  )
}

const DEMO_ROWS: AlertRow[] = [
  { alert_id: -1, station_id: 'PNQ', station_name: 'Pune', timestamp: new Date(Date.now() - 1000*60*18).toISOString(), severity: 'Critical', alert_type: 'Spike', parameter: 'pressure', observed_value: 946.1, expected_range: '955-960', change: '-12.4', anomaly_score: 0.94, likely_cause: 'POTENTIAL GENUINE METEOROLOGICAL EVENT', confidence: 94, evidence: ['Pressure deviation', 'Spatial correlation'], recommended_action: null, acknowledged: true, status: 'acknowledged', training_signal: null },
  { alert_id: -2, station_id: 'JAI', station_name: 'Jaipur', timestamp: new Date(Date.now() - 1000*60*32).toISOString(), severity: 'High', alert_type: 'Stuck', parameter: 'temp', observed_value: 67.3, expected_range: '30-35', change: '+32.1', anomaly_score: 0.91, likely_cause: 'SUSPECTED SENSOR FAULT', confidence: 91, evidence: ['Isolated spike', 'Cross-sensor inconsistency'], recommended_action: null, acknowledged: false, status: 'open', training_signal: null },
  { alert_id: -3, station_id: 'BHO', station_name: 'Bhopal', timestamp: new Date(Date.now() - 1000*60*45).toISOString(), severity: 'High', alert_type: 'Drift', parameter: 'temp', observed_value: 24.9, expected_range: '30-35', change: '-9.8', anomaly_score: 0.89, likely_cause: 'POTENTIAL GENUINE METEOROLOGICAL EVENT', confidence: 89, evidence: ['Regional trend'], recommended_action: null, acknowledged: true, status: 'acknowledged', training_signal: null },
  { alert_id: -4, station_id: 'BOM', station_name: 'Mumbai', timestamp: new Date(Date.now() - 1000*60*60).toISOString(), severity: 'Suspicious', alert_type: 'Corruption', parameter: 'humidity', observed_value: 105, expected_range: '60-80', change: '+25', anomaly_score: 0.76, likely_cause: 'SUSPECTED SENSOR FAULT', confidence: 76, evidence: ['Value out of bounds'], recommended_action: null, acknowledged: true, status: 'resolved', training_signal: null },
]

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
    <div className="space-y-4">
      <div>
        <h1 className="text-[22px] font-bold text-slate-900">Alert Reports</h1>
        <p className="mt-1 text-sm text-slate-500">
          Every alert raised, filterable and exportable. Acknowledge or override from here too.
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3">
        <Select label="Severity" value={filters.severity ?? ''} options={SEVERITIES}
          onChange={(v) => setFilters((f) => ({ ...f, severity: v || undefined }))} />
        <Select label="Station" value={filters.station ?? ''} options={STATIONS}
          onChange={(v) => setFilters((f) => ({ ...f, station: v || undefined }))} />
        <Select label="Status" value={filters.status ?? ''} options={STATUSES}
          onChange={(v) => setFilters((f) => ({ ...f, status: v || undefined }))} />
        <span className="text-sm text-slate-500">{rows.length} alerts</span>
        <a href={api.exportUrl(filters)}
           className="ml-auto rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold
                      text-white hover:bg-blue-700">
          Export CSV
        </a>
      </div>

      {err && <p className="text-[11px] text-danger-700">{err}</p>}

      <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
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
        {rows.length === 0 && (
          <div className="px-3 py-6 text-center">
            <p className="text-xs text-slate-500 mb-4">No live alerts match these filters. Showing demo history.</p>
            <table className="w-full text-xs text-left">
              <tbody className="divide-y divide-slate-200">
                {DEMO_ROWS.map((a) => (
                  <tr key={a.alert_id} className="align-top hover:bg-slate-50">
                    <td className="px-3 py-2 font-medium text-navy-800">{a.station_name}</td>
                    <td className="px-3 py-2"><SeverityBadge severity={a.severity} /></td>
                    <td className="px-3 py-2">
                      <span className="rounded bg-slate-200 px-1.5 py-0.5 text-[11px] font-medium text-navy-700">{a.alert_type}</span>
                    </td>
                    <td className="px-3 py-2 text-slate-500">{causeLabel(a.likely_cause)}</td>
                    <td className="px-3 py-2 tabular-nums">{a.observed_value} <span className="text-slate-400">{a.parameter}</span></td>
                    <td className="px-3 py-2 tabular-nums text-slate-500">{a.expected_range}</td>
                    <td className="px-3 py-2 tabular-nums">{a.anomaly_score.toFixed(2)}</td>
                    <td className="px-3 py-2">
                      <span className="text-slate-500">{a.status}</span>
                    </td>
                    <td className="px-3 py-2">
                      <span className="text-[11px] text-slate-400">Demo</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
