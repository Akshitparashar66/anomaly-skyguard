import { useSkyguard } from '../lib/skyguard'
import { isReporting, STATIONS } from '../lib/stations'

type Tone = 'ok' | 'warn' | 'bad' | 'idle'

const DOT: Record<Tone, string> = {
  ok: 'bg-green-500', warn: 'bg-amber-500', bad: 'bg-red-500', idle: 'bg-slate-300',
}
const TEXT: Record<Tone, string> = {
  ok: 'text-green-600', warn: 'text-amber-600', bad: 'text-red-600', idle: 'text-slate-400',
}

function Row({ label, tone, value, title }:
  { label: string; tone: Tone; value: string; title?: string }) {
  return (
    <li className="flex items-center justify-between gap-3" title={title}>
      <span className="flex items-center gap-2.5 text-slate-600">
        <span className={`h-2 w-2 rounded-full ${DOT[tone]}`} />
        {label}
      </span>
      <span className={`font-medium ${TEXT[tone]}`}>{value}</span>
    </li>
  )
}

/** Every row is a live check, not a label: a green board that is always green
 *  tells an operator nothing on the day something is actually down. */
export default function SystemStatus() {
  const { live, health, healthOk, rowsOk } = useSkyguard()

  const api: [Tone, string] =
    healthOk == null ? ['idle', 'Checking'] : healthOk ? ['ok', 'Operational'] : ['bad', 'Unreachable']

  const ws: [Tone, string] = live.connected ? ['ok', 'Connected'] : ['warn', 'Reconnecting']

  const ml: [Tone, string] =
    !health ? ['idle', healthOk === false ? 'Unknown' : 'Checking']
    : !health.scoring_enabled ? ['bad', 'Disabled']
    : health.calibration && !health.calibration.bootstrapped ? ['warn', 'Uncalibrated']
    : ['ok', 'Operational']

  const db: [Tone, string] =
    rowsOk == null ? ['idle', 'Checking'] : rowsOk ? ['ok', 'Connected'] : ['bad', 'Unreachable']

  const byId = new Map(live.stations.map((s) => [s.station_id, s]))
  const online = STATIONS.filter((m) => isReporting(byId.get(m.id))).length
  const total = STATIONS.length
  const nodes: [Tone, string] =
    live.stations.length === 0 ? ['idle', 'Waiting']
    : [online === total ? 'ok' : online === 0 ? 'bad' : 'warn', `${online} / ${total} Online`]

  return (
    <div className="rounded-xl border border-slate-200 p-4">
      <div className="mb-3 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
        System Status
      </div>
      <ul className="space-y-2.5 text-[13px]">
        <Row label="API" tone={api[0]} value={api[1]} />
        <Row label="WebSocket" tone={ws[0]} value={ws[1]} />
        <Row label="ML Engine" tone={ml[0]} value={ml[1]}
             title="Scoring models loaded and severity bands calibrated" />
        <Row label="Database" tone={db[0]} value={db[1]} />
        <Row label="Stations" tone={nodes[0]} value={nodes[1]} />
      </ul>
    </div>
  )
}
