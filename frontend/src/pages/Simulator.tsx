import { useEffect, useState } from 'react'
import { api, type SimulatorInfo } from '../lib/api'
import { useSkyguard } from '../lib/skyguard'
import { ISOLATED, PARAM_LABEL, SCORED, STATIONS } from '../lib/stations'

const SENSOR_FAULTS: { kind: string; label: string; blurb: string }[] = [
  { kind: 'spike', label: 'Scenario 01 — Sensor Spike', blurb: 'Show isolated faulty reading.' },
  { kind: 'drift', label: 'Scenario 02 — Sensor Drift', blurb: 'Show gradual anomaly.' },
  { kind: 'stuck', label: 'Scenario 03 — Stuck Sensor', blurb: 'Show frozen measurement.' },
  { kind: 'corruption', label: 'Data Corruption', blurb: 'Value outside physical range.' },
  { kind: 'comm-failure', label: 'Scenario 04 — Communication Failure', blurb: 'Show station-level transmission loss.' },
]

const CARD = 'rounded-xl border border-slate-200 bg-white p-5'
const OPTION = 'rounded-lg border border-slate-200 px-4 py-3 text-left transition-colors hover:border-blue-400 hover:bg-blue-50/50'

export default function Simulator() {
  const { live } = useSkyguard()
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
    <div className="mx-auto max-w-5xl space-y-4">
      <div>
        <h1 className="text-[22px] font-bold text-slate-900">Fault Simulator</h1>
        <p className="mt-1 text-sm text-slate-500">
          Demo controls. Faults are applied after the data source and before any detection
          stage &mdash; the detector cannot tell an injected reading from a real one.
        </p>
      </div>

      <section className={CARD}>
        <h2 className="text-[15px] font-bold text-slate-900">Target station</h2>
        <div className="mt-3 flex flex-wrap gap-2">
          {STATIONS.map(({ id, name }) => (
            <button key={id} onClick={() => setStation(id)}
              className={`rounded-lg px-3 py-2 text-sm font-medium transition-colors
                ${station === id ? 'bg-blue-600 text-white' : 'bg-slate-100 text-slate-700 hover:bg-slate-200'}`}>
              {name}
              {ISOLATED.has(id) && <span className="ml-1 opacity-70">&bull; isolated</span>}
            </button>
          ))}
        </div>
        <div className="mt-4 flex items-center gap-2">
          <label htmlFor="sim-param" className="text-sm text-slate-600">Parameter</label>
          <select id="sim-param" value={param} onChange={(e) => setParam(e.target.value)}
            className="h-9 rounded-lg border border-slate-200 bg-white px-2.5 text-sm">
            {/* Only the scored parameters: a fault injected into anything
                else could never raise an alert. */}
            {SCORED.map((p) => <option key={p} value={p}>{PARAM_LABEL[p]}</option>)}
          </select>
        </div>
      </section>

      <section className={CARD}>
        <h2 className="text-[15px] font-bold text-slate-900">Sensor faults</h2>
        <p className="mt-1 text-sm text-slate-500">
          Isolated stations give the cleanest sensor-fault demo &mdash; no neighbour noise to argue with.
        </p>
        <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {SENSOR_FAULTS.map((f) => (
            <button key={f.kind} className={OPTION}
              onClick={() => run(
                () => api.inject({ kind: f.kind, station_id: station, param, duration_ticks: 20 }),
                `${f.label} injected at ${station}`)}>
              <div className="text-sm font-semibold text-slate-800">{f.label}</div>
              <div className="mt-0.5 text-xs text-slate-500">{f.blurb}</div>
            </button>
          ))}
        </div>
      </section>

      <section className={CARD}>
        <h2 className="text-[15px] font-bold text-slate-900">Regional weather event</h2>
        <p className="mt-1 text-sm text-slate-500">
          Not synthesized. The cluster&rsquo;s replay cursor jumps to a real historical window with a
          large departure from climatology, so every sensor at every station in the cluster moves
          together and stays physically consistent.
        </p>
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          {([['NW', 'Scenario 05 — Regional Event (North-west)', 'Delhi, Jaipur, Chandigarh'],
             ['WC', 'Scenario 05 — Regional Event (West coast)', 'Mumbai, Pune']] as const).map(([c, label, members]) => (
            <button key={c} className={OPTION}
              onClick={() => run(
                () => api.inject({ kind: 'regional-event', cluster: c, duration_ticks: 12 }),
                `Regional event staged across ${label}`)}>
              <div className="text-sm font-semibold text-slate-800">{label}</div>
              <div className="mt-0.5 text-xs text-slate-500">{members}</div>
            </button>
          ))}
        </div>
      </section>

      <section className={CARD}>
        <div className="flex items-center justify-between">
          <h2 className="text-[15px] font-bold text-slate-900">Active faults ({info?.faults.length ?? 0})</h2>
          <button onClick={() => run(api.resetSim, 'All faults cleared')}
            className="rounded-lg bg-slate-800 px-4 py-2 text-sm font-semibold text-white hover:bg-slate-700">
            Reset all
          </button>
        </div>
        {info && info.faults.length > 0 ? (
          <ul className="mt-3 divide-y divide-slate-100">
            {info.faults.map((f) => (
              <li key={f.fault_id} className="flex items-center justify-between py-2 text-sm">
                <span className="text-slate-800">
                  {f.kind} &middot; {f.station_id} &middot; {f.param}
                  <span className="ml-2 text-slate-500">
                    tick {f.ticks}{f.duration_ticks ? ` / ${f.duration_ticks}` : ''}
                  </span>
                </span>
                <button onClick={() => run(() => api.clearFault(f.fault_id), 'Fault cleared')}
                  className="text-xs font-medium text-red-600 hover:underline">
                  clear
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-2 text-sm text-slate-500">No faults injected. All stations reporting unmodified data.</p>
        )}
      </section>

      {msg && <p className="text-sm text-green-700">{msg}</p>}
      {err && <p className="text-sm text-red-600">{err}</p>}
    </div>
  )
}
