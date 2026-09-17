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
    <div className="space-y-6">
      <KpiCards stations={live.stations} alerts={live.alerts}
                tick={live.tick} connected={live.connected} />

      <div className="flex items-center gap-4 px-2">
        <span className={`inline-flex items-center gap-2 text-xs font-medium
          ${live.connected ? 'text-healthy-600' : 'text-danger-600'}`}>
          <span className={`h-2 w-2 rounded-full shadow-sm
            ${live.connected ? 'bg-healthy-600' : 'bg-danger-600'}`} />
          {live.connected ? 'Live' : 'Reconnecting'}
        </span>
        <label className="flex cursor-pointer items-center gap-2 text-xs font-medium text-slate-500 hover:text-slate-700 transition-colors">
          <input type="checkbox" checked={sound}
                 onChange={(e) => setSound(e.target.checked)}
                 className="accent-accent-500 h-3.5 w-3.5 rounded" />
          Alert sound
        </label>
        {selectedRow && (
          <div className="ml-auto flex items-center gap-3 text-xs font-medium text-slate-500">
            <HealthBadge score={selectedRow.health_score} />
            <span>Data quality {selectedRow.data_quality.toFixed(0)}%</span>
          </div>
        )}
      </div>

      <div className="grid gap-6 xl:grid-cols-[1fr_22rem_24rem] lg:grid-cols-[1fr_18rem_20rem]">
        <div className="h-[36rem] rounded-3xl bg-surface p-4 shadow-soft">
          <StationMap stations={live.stations} health={health}
                      selected={selected} onSelect={setSelected} />
        </div>
        <div className="h-[36rem] overflow-hidden rounded-3xl bg-surface p-6 shadow-soft flex flex-col">
          <AlertPanel alerts={live.alerts} selected={selected}
                      onSelect={setSelected} />
        </div>
        <div className="h-[36rem] overflow-auto rounded-3xl bg-surface p-6 shadow-soft">
          <StationDetail station={station} />
        </div>
      </div>
    </div>
  )
}
