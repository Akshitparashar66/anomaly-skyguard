import { useEffect, useState } from 'react'
import { ArrowDown, ArrowUp } from 'lucide-react'
import { api } from '../lib/api'
import { isLive } from '../lib/evidence'
import { sortByPriority } from '../lib/priority'
import {
  formatFeedTime, isReporting, PARAM_LABEL, RANGE_LIMIT, SCORED, STATION_BY_ID, STATIONS, UNIT,
  type Range,
} from '../lib/stations'
import { causeLabel, severityStyle } from '../lib/theme'
import type { AlertRow, Params, ReadingRow, StationLive, StationRow } from '../lib/types'
import ExplainsPanel from './ExplainsPanel'
import SeverityBadge from './SeverityBadge'
import StationIllustration from './StationIllustration'
import TrendChart, { ScoreChart } from './TrendChart'

type Tab = 'overview' | 'telemetry' | 'analysis' | 'history'
const TABS: [Tab, string][] = [
  ['overview', 'Overview'], ['telemetry', 'Telemetry'], ['analysis', 'Analysis'], ['history', 'History'],
]
const RANGES: Range[] = ['24H', '7D', '30D']

function coord(v: number, pos: string, neg: string) {
  return `${Math.abs(v).toFixed(2)}° ${v >= 0 ? pos : neg}`
}

function Segmented<T extends string>({ value, options, onChange, label }:
  { value: T; options: [T, string][]; onChange: (v: T) => void; label: string }) {
  return (
    <div role="group" aria-label={label} className="flex rounded-lg border border-slate-200 p-0.5">
      {options.map(([v, text]) => (
        <button key={v} onClick={() => onChange(v)} aria-pressed={value === v}
          className={`rounded-md px-2.5 py-1 text-xs font-semibold transition-colors
            ${value === v ? 'bg-blue-600 text-white' : 'text-slate-600 hover:bg-slate-100'}`}>
          {text}
        </button>
      ))}
    </div>
  )
}

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-lg border border-slate-200 px-3.5 py-3">
      <div className="text-xs text-slate-500">{label}</div>
      <div className="mt-1 text-[17px] font-bold tabular-nums text-slate-900">{value}</div>
      {hint && <div className="mt-0.5 text-[11px] text-slate-500">{hint}</div>}
    </div>
  )
}

type ReadingsStatus = 'loading' | 'error' | 'ready'

/** Readings for one station and range, re-polled while mounted. Keyed so a
 *  station switch never shows the previous station's series under the new name.
 *  Loading and failure are reported separately from "no data": against a
 *  hosted backend the first answer takes seconds, or a minute from cold, and
 *  showing "no readings" meanwhile reads as a station that never reported. */
function useReadings(stationId: string | null, range: Range): { rows: ReadingRow[]; status: ReadingsStatus } {
  const [state, setState] = useState<{ key: string; rows: ReadingRow[]; failed: boolean }>(
    { key: '', rows: [], failed: false })
  const key = `${stationId}|${range}`
  useEffect(() => {
    if (!stationId) return
    let alive = true
    const k = `${stationId}|${range}`
    const pull = () => api.readings(stationId, RANGE_LIMIT[range])
      .then((rows) => { if (alive) setState({ key: k, rows, failed: false }) })
      // A failed poll after a good one keeps the last good series on screen.
      .catch(() => { if (alive) setState((s) => (s.key === k ? s : { key: k, rows: [], failed: true })) })
    pull()
    const id = setInterval(pull, 5000)
    return () => { alive = false; clearInterval(id) }
  }, [stationId, range])
  if (state.key !== key) return { rows: [], status: 'loading' }
  return { rows: state.rows, status: state.failed ? 'error' : 'ready' }
}

const READINGS_MESSAGE: Record<ReadingsStatus, string> = {
  loading: 'Loading readings... a sleeping backend can take up to a minute to wake.',
  error: "Couldn't reach the backend. Retrying every 5 seconds.",
  ready: 'No readings recorded yet.',
}

function ReadingsPlaceholder({ status, className = '' }: { status: ReadingsStatus; className?: string }) {
  return (
    <p role="status" className={`grid place-items-center px-4 text-center text-xs
      ${status === 'error' ? 'text-red-600' : 'text-slate-500'} ${className}`}>
      {READINGS_MESSAGE[status]}
    </p>
  )
}

function useStationAlerts(stationId: string | null, enabled: boolean) {
  const [state, setState] = useState<{ id: string | null; rows: AlertRow[] }>({ id: null, rows: [] })
  useEffect(() => {
    if (!stationId || !enabled) return
    let alive = true
    const pull = () => api.alerts({ station: stationId })
      .then((rows) => { if (alive) setState({ id: stationId, rows }) })
      .catch(() => {})
    pull()
    const id = setInterval(pull, 10_000)
    return () => { alive = false; clearInterval(id) }
  }, [stationId, enabled])
  return state.id === stationId ? state.rows : null
}

const STATUS_TONE: Record<AlertRow['status'], string> = {
  open: 'bg-red-50 text-red-700',
  acknowledged: 'bg-blue-50 text-blue-700',
  resolved: 'bg-green-50 text-green-700',
  overridden: 'bg-slate-100 text-slate-600',
}

export default function StationDetail({
  stationId, station, prev, row, alerts, feedTime, connected, onSelect,
}: {
  stationId: string | null
  station: StationLive | undefined
  /** The same station on the previous tick, for reading deltas. */
  prev: StationLive | undefined
  row: StationRow | undefined
  alerts: AlertRow[]
  /** The live tick's timestamp; the reading history lags it by a poll. */
  feedTime: string | null
  connected: boolean
  onSelect: (id: string) => void
}) {
  const [tab, setTab] = useState<Tab>('overview')
  const [param, setParam] = useState<Params>('temp')
  const [range, setRange] = useState<Range>('24H')
  const { rows: readings, status: readingsStatus } = useReadings(stationId, range)
  const history = useStationAlerts(stationId, tab === 'history')

  const meta = stationId ? STATION_BY_ID[stationId] : undefined
  if (!meta) {
    return (
      <div className="grid h-full place-items-center p-6 text-center text-sm text-slate-400">
        Select a station on the map or an alert to inspect it.
      </div>
    )
  }

  const reporting = isReporting(station)
  const [statusText, statusTone] =
    !reporting ? ['No data', 'bg-slate-100 text-slate-600']
    : station!.warming_up ? ['Warming up', 'bg-amber-50 text-amber-700']
    : ['Online', 'bg-green-50 text-green-700']
  const liveNow = connected && reporting
  const stationAlert = sortByPriority(alerts.filter((a) => a.station_id === meta.id && isLive(a)))[0]
  const lastTs = reporting ? feedTime
    : readings.length ? readings[readings.length - 1].timestamp : null
  const flaggedParam = station && !station.warming_up && station.severity !== 'Normal' ? station.parameter : null

  return (
    <div className="flex h-full flex-col">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <h2 className="text-[19px] font-bold text-slate-900">Station Details</h2>
          <span className={`inline-flex items-center gap-1.5 rounded-md px-2 py-0.5 text-xs font-semibold
            ${liveNow ? 'bg-green-50 text-green-700' : 'bg-slate-100 text-slate-500'}`}>
            <span className={`h-1.5 w-1.5 rounded-full ${liveNow ? 'bg-green-500' : 'bg-slate-400'}`} />
            {liveNow ? 'Live' : 'Offline'}
          </span>
        </div>
        <select value={meta.id} onChange={(e) => onSelect(e.target.value)} aria-label="Station"
          className="h-9 rounded-lg border border-slate-200 bg-white px-3 pr-8 text-sm font-medium
                     text-slate-800 focus:border-blue-400 focus:outline-none focus:ring-2 focus:ring-blue-100">
          {STATIONS.map((m) => <option key={m.id} value={m.id}>{m.name} ({m.id})</option>)}
        </select>
      </div>

      <div role="tablist" className="mt-2 flex gap-6 border-b border-slate-200">
        {TABS.map(([t, label]) => (
          <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}
            className={`-mb-px border-b-2 px-1 pb-2 text-sm font-medium transition-colors
              ${tab === t ? 'border-blue-600 text-blue-600' : 'border-transparent text-slate-500 hover:text-slate-800'}`}>
            {label}
          </button>
        ))}
      </div>

      <div className="-mr-2 mt-2.5 flex-1 overflow-auto pr-2">
        {tab === 'overview' && (
          <div className="space-y-2">
            <div className="flex gap-4">
              <StationIllustration className="h-[78px] w-[104px] shrink-0 rounded-lg border border-slate-200" />
              <div className="min-w-0 leading-[19px]">
                <div className="text-[16px] font-bold text-slate-900">{meta.name} ({meta.id})</div>
                <div className="text-[13px] text-slate-500">{meta.region}, India</div>
                <div className="text-[13px] text-slate-500">{coord(meta.lat, 'N', 'S')}, {coord(meta.lng, 'E', 'W')}</div>
                <div className="mt-1.5 flex flex-wrap items-center gap-3">
                  <span className={`inline-flex items-center gap-1.5 rounded-md px-2 py-0.5 text-xs font-semibold ${statusTone}`}>
                    <span className="h-1.5 w-1.5 rounded-full bg-current" />
                    {statusText}
                  </span>
                  <span className="text-xs text-slate-500">Last data: {formatFeedTime(lastTs)}</span>
                </div>
              </div>
            </div>

            <div className="grid grid-cols-[1fr_1fr_1.25fr] divide-x divide-slate-200 rounded-lg border border-slate-200">
              {SCORED.map((p) => {
                const v = reporting ? station!.reading[p] : null
                const before = prev?.reading[p]
                const d = v != null && before != null ? v - before : null
                const hot = flaggedParam === p
                return (
                  <div key={p} className="px-3 py-2">
                    <div className="text-[13px] text-slate-500">{PARAM_LABEL[p]}</div>
                    <div className="mt-0.5 flex flex-wrap items-baseline gap-x-1.5">
                      <span className={`whitespace-nowrap text-[18px] font-bold tabular-nums ${hot ? 'text-red-600' : 'text-slate-900'}`}>
                        {v == null ? '--' : v.toFixed(1)}
                        <span className="ml-1 text-[13px] font-semibold">{UNIT[p]}</span>
                      </span>
                      {d != null && Math.abs(d) >= 0.05 && (
                        <span className={`inline-flex items-center whitespace-nowrap text-xs font-medium tabular-nums
                          ${hot ? 'text-red-600' : 'text-slate-500'}`}
                          title="Change since the previous reading">
                          {d > 0 ? <ArrowUp size={12} /> : <ArrowDown size={12} />}
                          {Math.abs(d).toFixed(1)}
                        </span>
                      )}
                    </div>
                  </div>
                )
              })}
            </div>

            <div className="rounded-lg border border-slate-200 p-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex gap-1.5">
                  {SCORED.map((p) => (
                    <button key={p} onClick={() => setParam(p)} aria-pressed={param === p}
                      className={`rounded-md px-3 py-1.5 text-xs font-semibold transition-colors
                        ${param === p ? 'bg-blue-600 text-white' : 'bg-slate-100 text-slate-600 hover:bg-slate-200'}`}>
                      {PARAM_LABEL[p]}
                    </button>
                  ))}
                </div>
                <Segmented label="Time range" value={range} onChange={setRange}
                  options={RANGES.map((r) => [r, r])} />
              </div>
              <div className="mt-1">
                {readings.length ? (
                  <TrendChart readings={readings} parameter={param} range={range} />
                ) : (
                  <ReadingsPlaceholder status={readingsStatus} className="h-[120px]" />
                )}
              </div>
            </div>

            {station ? (
              <ExplainsPanel station={station} onViewFull={() => setTab('analysis')} />
            ) : (
              <p className="rounded-lg border border-slate-200 bg-slate-50 px-3.5 py-3 text-sm text-slate-500">
                No live reading from this station, so there is nothing to explain yet.
              </p>
            )}
          </div>
        )}

        {tab === 'telemetry' && (
          <div>
            <div className="mb-3 flex items-center justify-between gap-2">
              <p className="text-xs text-slate-500">
                {readings.length ? `${readings.length} readings, newest first. Times are feed time.` : ' '}
              </p>
              <Segmented label="Time range" value={range} onChange={setRange} options={RANGES.map((r) => [r, r])} />
            </div>
            <div className="overflow-x-auto rounded-lg border border-slate-200">
              <table className="w-full text-xs">
                <thead className="bg-slate-50 text-left text-[11px] uppercase tracking-wide text-slate-500">
                  <tr>
                    {([['Time (IST)'], ['°C'], ['RH %'], ['hPa'], ['Rain mm', 'Stored, never scored'],
                       ['Score', 'Fused anomaly score; the dot is its severity band']] as const).map(([h, tip]) => (
                      <th key={h} title={tip} className="whitespace-nowrap px-2.5 py-2 font-medium">{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {[...readings].reverse().map((r) => (
                    <tr key={r.reading_id} className="tabular-nums">
                      <td className="whitespace-nowrap px-2.5 py-1.5 text-slate-600">
                        {formatFeedTime(r.timestamp).replace(' IST', '')}
                      </td>
                      <td className="px-2.5 py-1.5">{r.temp?.toFixed(1) ?? '--'}</td>
                      <td className="px-2.5 py-1.5">{r.humidity?.toFixed(1) ?? '--'}</td>
                      <td className="px-2.5 py-1.5">{r.pressure?.toFixed(1) ?? '--'}</td>
                      <td className="px-2.5 py-1.5 text-slate-500">{r.rainfall?.toFixed(1) ?? '--'}</td>
                      <td className="whitespace-nowrap px-2.5 py-1.5" title={r.severity ?? undefined}>
                        {r.severity && (
                          <span className="mr-1.5 inline-block h-2 w-2 rounded-full"
                                style={{ background: severityStyle(r.severity).hex }} />
                        )}
                        {r.final_score?.toFixed(2) ?? '--'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {readings.length === 0 && <ReadingsPlaceholder status={readingsStatus} className="py-6" />}
            </div>
          </div>
        )}

        {tab === 'analysis' && (
          <div className="space-y-5">
            {station ? (
              <ExplainsPanel station={station} alert={stationAlert} full />
            ) : (
              <p className="text-sm text-slate-500">No live reading from this station.</p>
            )}

            <div>
              <div className="mb-1 flex items-center justify-between gap-2">
                <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500">Anomaly score</h4>
                <Segmented label="Time range" value={range} onChange={setRange} options={RANGES.map((r) => [r, r])} />
              </div>
              <p className="mb-1 text-[11px] text-slate-500">Dashed lines: Suspicious at 0.40, High at 0.70.</p>
              {readings.length ? (
                <ScoreChart readings={readings} range={range} />
              ) : (
                <ReadingsPlaceholder status={readingsStatus} className="h-36" />
              )}
            </div>

            {row && (
              <div>
                <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-500">Sensor health</h4>
                <div className="grid grid-cols-2 gap-3">
                  <Stat label="Health score" value={`${row.health_score.toFixed(0)} / 100`} />
                  <Stat label="Data quality" value={`${row.data_quality.toFixed(0)}%`} />
                  <Stat label="Condition" value={row.degradation_state ?? 'Stable'}
                    hint={row.health_trend != null
                      ? `${row.health_trend > 0 ? '+' : ''}${row.health_trend.toFixed(1)} health points per day` : undefined} />
                  <Stat label="Maintenance" value={row.predicted_maintenance_at
                      ? formatFeedTime(row.predicted_maintenance_at, true) : 'Not due'}
                    hint={row.predicted_maintenance_at ? 'Predicted service date' : undefined} />
                </div>
              </div>
            )}
          </div>
        )}

        {tab === 'history' && (
          history == null ? (
            <p className="py-6 text-center text-xs text-slate-500">Loading alert history&hellip;</p>
          ) : history.length === 0 ? (
            <p className="py-6 text-center text-sm text-slate-500">No alerts on record for {meta.name}.</p>
          ) : (
            <ul className="space-y-2">
              {[...history].sort((a, b) => b.alert_id - a.alert_id).slice(0, 50).map((a) => (
                <li key={a.alert_id} className="rounded-lg border border-slate-200 px-3.5 py-2.5">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <SeverityBadge severity={a.severity} />
                      <span className="text-[13px] font-semibold text-slate-800">{causeLabel(a.likely_cause)}</span>
                    </div>
                    <span className={`rounded-md px-2 py-0.5 text-[11px] font-semibold capitalize ${STATUS_TONE[a.status]}`}>
                      {a.status}
                    </span>
                  </div>
                  <div className="mt-1 text-xs text-slate-500">
                    {PARAM_LABEL[a.parameter]} {a.observed_value ?? '--'} {UNIT[a.parameter]} · {a.alert_type.replace('-', ' ')}
                    {' · '}score {a.anomaly_score.toFixed(2)} · {formatFeedTime(a.timestamp, true)}
                  </div>
                  {a.training_signal && (
                    <div className="mt-1 text-xs text-slate-600">Operator: {a.training_signal}</div>
                  )}
                </li>
              ))}
            </ul>
          )
        )}
      </div>
    </div>
  )
}
