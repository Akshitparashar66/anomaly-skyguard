import { useEffect, useState } from 'react'
import { api, type SimulatorInfo } from '../lib/api'
import { useLive } from '../lib/useLive'

const STATIONS: [string, string][] = [
  ['DEL', 'Delhi'], ['JAI', 'Jaipur'], ['CHD', 'Chandigarh'],
  ['BOM', 'Mumbai'], ['PNQ', 'Pune'],
  ['BHO', 'Bhopal'], ['CCU', 'Kolkata'], ['MAA', 'Chennai'],
]
const ISOLATED = new Set(['BHO', 'CCU', 'MAA'])

const SENSOR_FAULTS: { kind: string; label: string; blurb: string }[] = [
  { kind: 'spike', label: 'Spike', blurb: 'One displaced reading' },
  { kind: 'drift', label: 'Drift', blurb: 'Slow ramp, invisible per reading' },
  { kind: 'stuck', label: 'Stuck', blurb: 'Sensor freezes on one value' },
  { kind: 'corruption', label: 'Corruption', blurb: 'Value outside physical range' },
  { kind: 'comm-failure', label: 'Comm failure', blurb: 'Station stops transmitting' },
]

export default function Simulator() {
  const live = useLive()
  const [station, setStation] = useState('CCU')
  const [param, setParam] = useState('temp')
  const [info, setInfo] = useState<SimulatorInfo | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)

  const refresh = () => api.faults().then(setInfo).catch(() => {})
  useEffect(() => { refresh() }, [live.tick])

  const run = async (fn: () => Promise<unknown>, note: string) => {
    setErr(null)
    try { await fn(); setMsg(note); refresh() }
    catch (e) { setErr(e instanceof Error ? e.message : String(e)); setMsg(null) }
  }

  return (
    <div className="mx-auto max-w-4xl space-y-4 p-4">
      <div className="rounded border border-amber-600/30 bg-amber-600/5 px-3 py-2">
        <p className="text-xs text-amber-700">
          Demo controls. Faults are applied after the data source and before any
          detection stage &mdash; the detector cannot tell an injected reading from
          a real one.
        </p>
      </div>

      <section className="rounded border border-slate-200 bg-white p-3">
        <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
          Target station
        </h2>
        <div className="mt-2 flex flex-wrap gap-1">
          {STATIONS.map(([id, name]) => (
            <button key={id} onClick={() => setStation(id)}
              className={`rounded px-2.5 py-1.5 text-xs font-medium transition-colors
                ${station === id ? 'bg-teal-700 text-slate-50'
                                 : 'bg-slate-200 text-navy-700 hover:bg-slate-300'}`}>
              {name}
              {ISOLATED.has(id) && <span className="ml-1 opacity-60">&bull; isolated</span>}
            </button>
          ))}
        </div>
        <div className="mt-3 flex items-center gap-2">
          <label className="text-[11px] text-slate-500">Parameter</label>
          <select value={param} onChange={(e) => setParam(e.target.value)}
            className="rounded border border-slate-200 px-2 py-1 text-xs">
            {/* Only the scored parameters: a fault injected into anything
                else could never raise an alert. */}
            {['temp', 'humidity', 'pressure'].map((p) =>
              <option key={p} value={p}>{p}</option>)}
          </select>
        </div>
      </section>

      <section className="rounded border border-slate-200 bg-white p-3">
        <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
          Sensor faults
        </h2>
        <p className="mt-1 text-[11px] text-slate-500">
          Isolated stations give the cleanest sensor-fault demo &mdash; no neighbour
          noise to argue with.
        </p>
        <div className="mt-2 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
          {SENSOR_FAULTS.map((f) => (
            <button key={f.kind}
              onClick={() => run(
                () => api.inject({ kind: f.kind, station_id: station, param,
                                   duration_ticks: 20 }),
                `${f.label} injected at ${station}`)}
              className="rounded border border-slate-200 px-3 py-2 text-left
                         transition-colors hover:border-teal-700 hover:bg-teal-700/5">
              <div className="text-xs font-medium text-navy-800">{f.label}</div>
              <div className="text-[11px] text-slate-500">{f.blurb}</div>
            </button>
          ))}
        </div>
      </section>

      <section className="rounded border border-slate-200 bg-white p-3">
        <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
          Regional weather event
        </h2>
        <p className="mt-1 text-[11px] text-slate-500">
          Not synthesized. The cluster&rsquo;s replay cursor jumps to a real
          historical window with a large departure from climatology, so every
          sensor at every station in the cluster moves together and stays
          physically consistent.
        </p>
        <div className="mt-2 grid gap-2 sm:grid-cols-2">
          {([['NW', 'North-west', 'Delhi, Jaipur, Chandigarh'],
             ['WC', 'West coast', 'Mumbai, Pune']] as const).map(([c, label, members]) => (
            <button key={c}
              onClick={() => run(
                () => api.inject({ kind: 'regional-event', cluster: c,
                                   duration_ticks: 12 }),
                `Regional event staged across ${label}`)}
              className="rounded border border-slate-200 px-3 py-2 text-left
                         transition-colors hover:border-teal-700 hover:bg-teal-700/5">
              <div className="text-xs font-medium text-navy-800">{label}</div>
              <div className="text-[11px] text-slate-500">{members}</div>
            </button>
          ))}
        </div>
      </section>

      <section className="rounded border border-slate-200 bg-white p-3">
        <div className="flex items-center justify-between">
          <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
            Active faults ({info?.faults.length ?? 0})
          </h2>
          <button onClick={() => run(api.resetSim, 'All faults cleared')}
            className="rounded bg-navy-700 px-3 py-1.5 text-xs font-medium
                       text-slate-50 hover:bg-navy-600">
            Reset all
          </button>
        </div>
        {info && info.faults.length > 0 ? (
          <ul className="mt-2 divide-y divide-slate-200">
            {info.faults.map((f) => (
              <li key={f.fault_id}
                  className="flex items-center justify-between py-1.5 text-xs">
                <span className="text-navy-800">
                  {f.kind} &middot; {f.station_id} &middot; {f.param}
                  <span className="ml-2 text-slate-500">
                    tick {f.ticks}{f.duration_ticks ? ` / ${f.duration_ticks}` : ''}
                  </span>
                </span>
                <button onClick={() => run(() => api.clearFault(f.fault_id), 'Fault cleared')}
                  className="text-[11px] text-danger-700 hover:underline">
                  clear
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-2 text-[11px] text-slate-500">
            No faults injected. All stations reporting unmodified data.
          </p>
        )}
      </section>

      {msg && <p className="text-[11px] text-healthy-700">{msg}</p>}
      {err && <p className="text-[11px] text-danger-700">{err}</p>}
    </div>
  )
}
