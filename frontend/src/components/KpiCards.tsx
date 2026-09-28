import type { ReactNode } from 'react'
import { Bell, CloudRain, RadioTower, TrendingUp, Wrench } from 'lucide-react'
import { isLive, isSensorFault, WEATHER_EVENT } from '../lib/evidence'
import { sortByPriority } from '../lib/priority'
import { formatFeedTime, isReporting, PARAM_LABEL, STATION_BY_ID, STATIONS } from '../lib/stations'
import type { Live } from '../lib/useLive'

const TICK_EXPLAINER =
  'The time of the archive hour the feed is on. Each tick is one synchronised ' +
  'snapshot of all 8 stations at the same instant, scored together: the spatial ' +
  'channel compares a station against what its neighbours read at that same ' +
  'instant, which is why every number on this dashboard moves at once.'

const ICON_TONE = {
  blue: 'bg-blue-50 text-blue-600',
  red: 'bg-red-50 text-red-600',
}

function Card({ icon, tone, label, value, children }: {
  icon: ReactNode; tone: keyof typeof ICON_TONE; label: string; value: string; children: ReactNode
}) {
  return (
    <div className="flex gap-4 rounded-xl border border-slate-200 bg-white px-5 py-3.5">
      <div className={`grid h-14 w-14 shrink-0 place-items-center rounded-full ${ICON_TONE[tone]}`}>
        {icon}
      </div>
      <div className="min-w-0">
        <div className="text-[12.5px] font-semibold uppercase tracking-wide text-slate-600">{label}</div>
        <div className="mt-0.5 text-[30px] font-bold leading-tight tabular-nums text-slate-900">{value}</div>
        <div className="mt-1 space-y-1 text-[13px]">{children}</div>
      </div>
    </div>
  )
}

export default function KpiCards({ live, openedAt }: { live: Live; openedAt: number }) {
  const byId = new Map(live.stations.map((s) => [s.station_id, s]))
  const reporting = STATIONS.filter((m) => isReporting(byId.get(m.id))).length
  const total = STATIONS.length
  const warming = live.stations.some((s) => s.warming_up)

  const active = live.alerts.filter(isLive)
  const bands = (['Critical', 'High', 'Suspicious'] as const)
    .map((b) => [b, active.filter((a) => a.severity === b).length] as const)
    .filter(([, n]) => n > 0)
  const fresh = live.seedMaxId == null ? null
    : active.filter((a) => a.alert_id > live.seedMaxId!).length
  const since = new Date(openedAt).toLocaleTimeString('en-GB',
    { hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Kolkata' })

  const faults = sortByPriority(active.filter(isSensorFault))
  const top = faults[0]
  const events = active.filter((a) => a.likely_cause === WEATHER_EVENT)
  const eventStations = [...new Set(events.map((a) => a.station_id))]
    .map((id) => STATION_BY_ID[id]).filter(Boolean)
  // Two stations of one cluster moving together is the regional signature; so
  // is a replayed regional window, which the backend tags as such.
  const perCluster = eventStations.map((m) => m.cluster).filter(Boolean)
  const regional = events.some((a) => a.alert_type === 'Regional-event')
    || perCluster.length > new Set(perCluster).size

  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 2xl:grid-cols-4">
      <Card icon={<RadioTower size={26} />} tone="blue" label="Stations reporting"
            value={`${reporting} / ${total}`}>
        {live.stations.length === 0 ? (
          <p className="text-slate-500">Waiting for the live feed</p>
        ) : (
          <p className={`flex items-center gap-2 font-medium ${reporting === total ? 'text-green-600' : 'text-red-600'}`}>
            <span className={`h-2 w-2 rounded-full ${reporting === total ? 'bg-green-500' : 'bg-red-500'}`} />
            {reporting === total ? 'All stations online' : `${total - reporting} not reporting`}
          </p>
        )}
        <p className="cursor-help text-slate-500" title={TICK_EXPLAINER}>
          Last update: {formatFeedTime(live.timestamp)}
        </p>
      </Card>

      <Card icon={<Bell size={26} />} tone="red" label="Open alerts" value={String(active.length)}>
        {warming && active.length === 0 ? (
          <p className="text-amber-600">Warming up - baseline still filling</p>
        ) : bands.length === 0 ? (
          <p className="font-medium text-green-600">No open alerts</p>
        ) : (
          <p className="font-medium text-red-600">
            {bands.map(([b, n]) => `${n} ${b}`).join(' · ')}
          </p>
        )}
        {fresh != null && (
          <p className="flex items-center gap-1.5 text-slate-500">
            <TrendingUp size={15} className={fresh > 0 ? 'text-red-500' : 'text-slate-400'} />
            {fresh} since {since}
          </p>
        )}
      </Card>

      <Card icon={<Wrench size={26} />} tone="red" label="Suspected sensor faults"
            value={String(faults.length)}>
        {top ? (
          <>
            <p className="font-medium text-slate-800">
              {top.station_name ?? top.station_id} · {PARAM_LABEL[top.parameter]}
              {faults.length > 1 && <span className="text-slate-500"> +{faults.length - 1} more</span>}
            </p>
            <p className="text-slate-500">Requires operator review</p>
          </>
        ) : (
          <p className="text-slate-500">No sensor faults suspected</p>
        )}
      </Card>

      <Card icon={<CloudRain size={26} />} tone="blue" label="Weather events" value={String(events.length)}>
        {events.length ? (
          <>
            <p className="truncate font-medium text-slate-800">
              {eventStations.map((m) => m.name).join(', ')}
            </p>
            <p className="text-slate-500">
              {regional ? 'Regional correlation detected' : 'No maintenance needed'}
            </p>
          </>
        ) : (
          <p className="text-slate-500">No genuine events detected</p>
        )}
      </Card>
    </div>
  )
}
