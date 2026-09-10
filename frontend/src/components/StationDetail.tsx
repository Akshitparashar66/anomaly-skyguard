import { useEffect, useState } from 'react'
import { api } from '../lib/api'
import type { Params, ReadingRow, StationLive } from '../lib/types'
import ExplainsPanel from './ExplainsPanel'
import TrendChart from './TrendChart'

const PARAMS: Params[] = ['temp', 'humidity', 'pressure', 'wind_speed']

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
    // Poll on a fixed interval rather than depending on the station's score.
    // Scores change every tick (~2s) and a round trip to a hosted database
    // takes longer than that, so a score dependency tore down each request
    // before it resolved and the chart stayed permanently empty.
    const id = setInterval(pull, 5000)
    return () => { live = false; clearInterval(id) }
  }, [stationId])

  if (!station) {
    return (
      <div className="rounded border border-slate-200 bg-white p-6 text-center
                      text-xs text-slate-500">
        Select a station on the map or an alert to inspect it.
      </div>
    )
  }

  const vals = readings.map((r) => r[param]).filter((v): v is number => v != null)
  const min = vals.length ? Math.min(...vals) : null
  const max = vals.length ? Math.max(...vals) : null
  const mean = vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : null

  return (
    <div className="space-y-3">
      <section className="rounded border border-slate-200 bg-white p-3">
        <div className="flex items-baseline justify-between">
          <h3 className="text-sm font-semibold text-navy-800">{station.name}</h3>
          <span className="text-[11px] text-slate-500">{station.station_id}</span>
        </div>

        <div className="mt-2 flex flex-wrap gap-1">
          {PARAMS.map((p) => (
            <button key={p} onClick={() => setParam(p)}
              className={`rounded px-2 py-1 text-[11px] font-medium transition-colors
                ${param === p ? 'bg-teal-700 text-slate-50'
                              : 'bg-slate-200 text-navy-700 hover:bg-slate-300'}`}>
              {p}
            </button>
          ))}
        </div>

        <TrendChart readings={readings} parameter={param} />

        <div className="mt-2 grid grid-cols-3 gap-2 border-t border-slate-200 pt-2">
          {([['min', min], ['mean', mean], ['max', max]] as const).map(([label, v]) => (
            <div key={label}>
              <div className="text-[10px] uppercase tracking-wide text-slate-500">
                {label}
              </div>
              <div className="text-sm tabular-nums text-navy-800">
                {v == null ? '--' : v.toFixed(1)}
              </div>
            </div>
          ))}
        </div>
        <p className="mt-1 text-[10px] text-slate-500">
          Historical trend over the last {readings.length} readings.
        </p>
      </section>

      <ExplainsPanel station={station} />
    </div>
  )
}
