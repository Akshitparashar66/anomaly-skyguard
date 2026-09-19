import { useEffect, useState } from 'react'
import { api } from '../lib/api'
import type { Params, ReadingRow, StationLive } from '../lib/types'
import ExplainsPanel from './ExplainsPanel'
import TrendChart from './TrendChart'

// The three SIH26073 names -- the only parameters the backend scores. Rainfall
// is stored but never scored, so a toggle for it would chart a series no alert
// can come from.
const PARAMS: Params[] = ['temp', 'humidity', 'pressure']

// Unit per parameter, matching backend config.UNITS. A bare "27.4" next to
// "1009.2" tells the operator nothing about which is which.
const UNITS: Partial<Record<Params, string>> = {
  temp: '°C', humidity: '%', pressure: ' hPa',
}

export default function StationDetail({ station }: { station: StationLive | null }) {
  const [readings, setReadings] = useState<ReadingRow[]>([])
  const [param, setParam] = useState<Params>('temp')
  const stationId = station?.station_id

  useEffect(() => {
    if (!stationId) return
    let live = true

    const pull = () => api.readings(stationId, 200)
      .then((r) => { if (live) setReadings(r) })
      .catch(() => { /* keep the last good chart rather than blanking it */ })

    pull()
    const id = setInterval(pull, 5000)
    return () => { live = false; clearInterval(id) }
  }, [stationId])

  if (!station) {
    return (
      <div className="flex h-full items-center justify-center p-6 text-center text-sm font-medium text-slate-400">
        Select a station on the map or an alert to inspect it.
      </div>
    )
  }

  const vals = readings.map((r) => r[param]).filter((v): v is number => v != null)
  const min = vals.length ? Math.min(...vals) : null
  const max = vals.length ? Math.max(...vals) : null
  const mean = vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : null

  return (
    <div className="flex h-full flex-col space-y-6">
      <section className="flex-shrink-0">
        <div className="flex items-baseline justify-between mb-4">
          <h3 className="text-xl font-bold text-slate-900">{station.name}</h3>
          <span className="text-xs font-semibold text-slate-400">{station.station_id}</span>
        </div>

        <div className="mb-4 flex flex-wrap gap-2">
          {PARAMS.map((p) => (
            <button key={p} onClick={() => setParam(p)}
              className={`rounded-xl px-3 py-1.5 text-xs font-semibold transition-all
                ${param === p ? 'bg-accent-500 text-white shadow-md'
                  : 'bg-slate-100 text-slate-600 hover:bg-slate-200'}`}>
              {p.replace('_', ' ')}
            </button>
          ))}
        </div>

        <div className="mb-4">
          <TrendChart readings={readings} parameter={param} />
        </div>

        <div className="grid grid-cols-3 gap-4 border-t border-slate-100 pt-4">
          {([['min', min], ['mean', mean], ['max', max]] as const).map(([label, v]) => (
            <div key={label}>
              <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
                {label}
              </div>
              <div className="text-lg font-bold tabular-nums text-slate-800">
                {v == null ? '--' : `${v.toFixed(1)}${UNITS[param] ?? ''}`}
              </div>
            </div>
          ))}
        </div>
        <p className="mt-2 text-xs font-medium text-slate-400">
          Historical trend over the last {readings.length} readings.
        </p>
      </section>

      <div className="border-t border-slate-100 pt-4 flex-1">
        <ExplainsPanel station={station} />
      </div>
    </div>
  )
}
