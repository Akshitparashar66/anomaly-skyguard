import { useEffect, useMemo } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import AlertPanel from '../components/AlertPanel'
import KpiCards from '../components/KpiCards'
import StationDetail from '../components/StationDetail'
import StationMap from '../components/StationMap'
import { isLive } from '../lib/evidence'
import { sortByPriority } from '../lib/priority'
import { useSkyguard } from '../lib/skyguard'
import { STATION_BY_ID, STATIONS } from '../lib/stations'
import { MAP_LEGEND } from '../lib/theme'

const PANEL = 'flex min-h-0 flex-col rounded-xl border border-slate-200 bg-white p-4'

export default function Dashboard() {
  const { live, prevStations, rows, openedAt } = useSkyguard()
  const [params, setParams] = useSearchParams()
  const param = params.get('station')
  const selected = param && STATION_BY_ID[param] ? param : null

  const select = (id: string) => setParams({ station: id })

  // Open on something worth looking at: the top-priority alert's station, or
  // the first station when nothing is wrong. Replaced, not pushed, so Back
  // leaves the dashboard instead of undoing a selection nobody made.
  useEffect(() => {
    if (selected || live.stations.length === 0) return
    const top = sortByPriority(live.alerts.filter(isLive))[0]
    setParams({ station: top?.station_id ?? STATIONS[0].id }, { replace: true })
  }, [selected, live.stations.length, live.alerts, setParams])

  const health = useMemo(
    () => Object.fromEntries(rows.map((r) => [r.station_id, r.health_score])), [rows])

  const station = live.stations.find((s) => s.station_id === selected)
  const prev = prevStations?.find((s) => s.station_id === selected)
  const row = rows.find((r) => r.station_id === selected)

  return (
    <div className="space-y-4">
      <KpiCards live={live} openedAt={openedAt} />

      <div className="grid gap-4 lg:grid-cols-2 xl:h-[calc(100vh-16rem)] xl:min-h-[620px]
                      xl:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)_minmax(0,1.4fr)]">
        <section className={`${PANEL} h-[560px] xl:h-auto`}>
          <div className="mb-3 flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
            <h2 className="text-[19px] font-bold text-slate-900">Live Station Map</h2>
            <ul className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-600">
              {MAP_LEGEND.map(([label, hex]) => (
                <li key={label} className="flex items-center gap-1.5">
                  <span className="h-2.5 w-2.5 rounded-full" style={{ background: hex }} />
                  {label}
                </li>
              ))}
            </ul>
          </div>
          <div className="min-h-0 flex-1">
            <StationMap stations={live.stations} health={health} selected={selected} onSelect={select} />
          </div>
        </section>

        <section className={`${PANEL} h-[560px] xl:h-auto`}>
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-[19px] font-bold text-slate-900">Live Alerts</h2>
            <Link to="/reports" className="text-[13px] font-medium text-blue-600 hover:text-blue-700">
              View All
            </Link>
          </div>
          <div className="min-h-0 flex-1">
            <AlertPanel alerts={live.alerts} selected={selected} onSelect={select} now={live.timestamp} />
          </div>
        </section>

        <section className={`${PANEL} min-h-[560px] lg:col-span-2 xl:col-span-1 xl:h-auto`}>
          <StationDetail stationId={selected} station={station} prev={prev} row={row}
            alerts={live.alerts} feedTime={live.timestamp} connected={live.connected} onSelect={select} />
        </section>
      </div>
    </div>
  )
}
