import { useEffect, useMemo, useState } from 'react'
import AlertPanel from '../components/AlertPanel'
import HealthBadge from '../components/HealthBadge'
import KpiCards from '../components/KpiCards'
import StationDetail from '../components/StationDetail'
import StationMap from '../components/StationMap'
import { api } from '../lib/api'
import { useAlertSound } from '../lib/useAlertSound'
import { useLive } from '../lib/useLive'
import type { StationRow } from '../lib/types'

export default function Dashboard() {
  const live = useLive()
  const [selected, setSelected] = useState<string | null>(null)
  const [rows, setRows] = useState<StationRow[]>([])
  const [sound, setSound] = useState(false)

  useAlertSound(live.alerts, sound)

  // health_score and data_quality are persisted, not carried on the socket.
  useEffect(() => {
    const pull = () => api.stations().then(setRows).catch(() => {})
    pull()
    const id = setInterval(pull, 10_000)
    return () => clearInterval(id)
  }, [])

  const health = useMemo(
    () => Object.fromEntries(rows.map((r) => [r.station_id, r.health_score])),
    [rows])

  const station = live.stations.find((s) => s.station_id === selected) ?? null
  const selectedRow = rows.find((r) => r.station_id === selected)

  return (
    <div className="space-y-3 p-4">
      <KpiCards stations={live.stations} alerts={live.alerts}
                tick={live.tick} connected={live.connected} />

      <div className="flex items-center gap-3">
        <span className={`inline-flex items-center gap-1.5 text-[11px]
          ${live.connected ? 'text-healthy-700' : 'text-danger-700'}`}>
          <span className={`h-1.5 w-1.5 rounded-full
            ${live.connected ? 'bg-healthy-700' : 'bg-danger-700'}`} />
          {live.connected ? 'Live' : 'Reconnecting'}
        </span>
        <label className="flex cursor-pointer items-center gap-1.5 text-[11px]
                          text-slate-500">
          <input type="checkbox" checked={sound}
                 onChange={(e) => setSound(e.target.checked)}
                 className="accent-teal-700" />
          Alert sound
        </label>
        {selectedRow && (
          <div className="ml-auto flex items-center gap-2 text-[11px] text-slate-500">
            <HealthBadge score={selectedRow.health_score} />
            <span>data quality {selectedRow.data_quality.toFixed(0)}%</span>
          </div>
        )}
      </div>

      <div className="grid gap-3 lg:grid-cols-[1fr_20rem_22rem]">
        <div className="h-[32rem]">
          <StationMap stations={live.stations} health={health}
                      selected={selected} onSelect={setSelected} />
        </div>
        <div className="h-[32rem]">
          <AlertPanel alerts={live.alerts} selected={selected}
                      onSelect={setSelected} />
        </div>
        <div className="h-[32rem] overflow-auto">
          <StationDetail station={station} />
        </div>
      </div>
    </div>
  )
}
