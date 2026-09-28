import type { ReactNode } from 'react'
import { ArrowRight, CircleCheck, CloudLightning, Eye, Hourglass, Info, TriangleAlert, WifiOff } from 'lucide-react'
import { reasoningLines } from '../lib/evidence'
import { ISOLATED } from '../lib/stations'
import { causeLabel } from '../lib/theme'
import type { AlertRow, StationLive } from '../lib/types'
import SeverityBadge from './SeverityBadge'

type Look = { icon: ReactNode; box: string; title: string }

function verdictLook(station: StationLive): Look {
  if (station.warming_up) {
    return { icon: <Hourglass size={20} />, box: 'border-slate-200 bg-slate-50 text-slate-500', title: 'text-slate-700' }
  }
  switch (station.likely_cause) {
    case 'NORMAL':
      return { icon: <CircleCheck size={20} />, box: 'border-green-200 bg-green-50 text-green-600', title: 'text-green-700' }
    case 'POTENTIAL GENUINE METEOROLOGICAL EVENT':
      return { icon: <CloudLightning size={20} />, box: 'border-blue-200 bg-blue-50 text-blue-600', title: 'text-blue-700' }
    case 'SUSPICIOUS - MONITOR':
      return { icon: <Eye size={20} />, box: 'border-amber-200 bg-amber-50 text-amber-600', title: 'text-amber-700' }
    case 'UNCERTAIN - OPERATOR REVIEW':
      return { icon: <TriangleAlert size={20} />, box: 'border-amber-200 bg-amber-50 text-amber-600', title: 'text-amber-700' }
    case 'COMMUNICATION FAILURE':
      return { icon: <WifiOff size={20} />, box: 'border-red-200 bg-red-50 text-red-600', title: 'text-red-700' }
    default:
      return { icon: <TriangleAlert size={20} />, box: 'border-red-200 bg-red-50 text-red-600', title: 'text-red-700' }
  }
}

// Each channel is its own calibrated 0-1 deviation, so the bar colour follows
// the same 0.40 / 0.70 cut-offs the severity bands use. Bars are read one at a
// time, not against each other: a spatial 0.5 and a temporal 0.5 are the same
// percentile of different distributions, not the same amount of anything.
function Channel({ label, value, note }: { label: string; value: number; note?: string }) {
  const color = value >= 0.7 ? 'bg-red-500' : value >= 0.4 ? 'bg-amber-500' : 'bg-green-500'
  return (
    <div className="grid grid-cols-[minmax(0,11rem)_1fr_2.5rem] items-center gap-3 text-[13px]">
      <span className="truncate text-slate-600">{label}</span>
      {note ? (
        <span className="col-span-2 text-xs text-slate-400">{note}</span>
      ) : (
        <>
          <div className="h-1.5 overflow-hidden rounded-full bg-slate-100">
            <div className={`h-full rounded-full ${color}`} style={{ width: `${Math.round(value * 100)}%` }} />
          </div>
          <span className="text-right font-medium tabular-nums text-slate-700">{value.toFixed(2)}</span>
        </>
      )}
    </div>
  )
}

const SHARE_LABEL: Record<string, string> = {
  temporal: 'Temporal', spatial: 'Spatial', cross_sensor: 'Cross-sensor',
}

export default function ExplainsPanel({ station, alert, full = false, onViewFull }: {
  station: StationLive
  /** The station's live alert, if any: carries the recommended action. */
  alert?: AlertRow
  full?: boolean
  onViewFull?: () => void
}) {
  const isolated = ISOLATED.has(station.station_id)
  const look = verdictLook(station)
  const lines = reasoningLines(station.evidence)
  const reasoning = lines.length
    ? `${lines.slice(0, 2).join('. ')}.`
    : 'No deviation evidence at this reading.'

  return (
    <section>
      <div className="flex items-center justify-between gap-3">
        <h3 title="Recomputed every tick, from one synchronised snapshot of all 8 stations."
            className="cursor-help text-[16px] font-bold text-slate-900">
          SkyGuard Explains
        </h3>
        {onViewFull && (
          <button onClick={onViewFull}
            className="inline-flex items-center gap-1 text-[13px] font-medium text-blue-600 hover:text-blue-700">
            View Full Analysis <ArrowRight size={15} />
          </button>
        )}
      </div>

      <div className={`mt-2 flex items-center gap-3 rounded-lg border px-3.5 py-2 ${look.box}`}>
        <span className="shrink-0">{look.icon}</span>
        <div className="min-w-0 flex-1">
          <p className={`text-[15px] font-bold leading-tight ${look.title}`}>
            {station.warming_up ? 'Warming up' : causeLabel(station.likely_cause)}
          </p>
          <p className="mt-0.5 text-xs text-slate-600">
            {station.warming_up
              ? 'Baseline still filling - scores are provisional'
              : `Anomaly score: ${station.final_score.toFixed(2)}`}
          </p>
        </div>
        {!station.warming_up && <SeverityBadge severity={station.severity} />}
      </div>

      {full && !station.warming_up && (
        // Never a bare quality bar: this measures distance from a band boundary,
        // so a Critical alert reports a LOWER number than a calm station and would
        // read as "less reliable".
        <p className="mt-2 text-xs text-slate-500">
          {station.confidence.toFixed(0)}% boundary confidence - how far the score sits
          from the nearest band edge, not the probability the verdict is right.
        </p>
      )}

      <div className="mt-2.5 space-y-1.5">
        <Channel label="Temporal deviation" value={station.temporal_score} />
        <Channel label="Spatial deviation" value={station.spatial_score}
          note={isolated ? 'No neighbours - spatial evidence unavailable' : undefined} />
        <Channel label="Cross-sensor inconsistency" value={station.cross_sensor_score} />
      </div>

      {!full && (
        <div className="mt-2.5 flex gap-2.5 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2"
             title={lines.join('\n')}>
          <Info size={16} className="mt-0.5 shrink-0 text-slate-500" />
          <p className="line-clamp-2 text-[12.5px] leading-snug text-slate-600">
            <span className="mr-1.5 font-semibold text-slate-700">Reasoning</span>{reasoning}
          </p>
        </div>
      )}

      {full && (
        <>
          {alert?.contributions && alert.contributions.length > 0 && (
            <div className="mt-5">
              <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                What drove the score
              </h4>
              <div className="mt-2 flex h-2.5 overflow-hidden rounded-full bg-slate-100">
                {alert.contributions.map((c, i) => (
                  <div key={c.channel} style={{ width: `${c.share * 100}%` }}
                       className={['bg-blue-600', 'bg-sky-400', 'bg-slate-400'][i % 3]} />
                ))}
              </div>
              <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-600">
                {alert.contributions.map((c, i) => (
                  <span key={c.channel} className="inline-flex items-center gap-1.5">
                    <span className={`h-2 w-2 rounded-full ${['bg-blue-600', 'bg-sky-400', 'bg-slate-400'][i % 3]}`} />
                    {SHARE_LABEL[c.channel] ?? c.channel} {(c.share * 100).toFixed(0)}%
                  </span>
                ))}
              </div>
            </div>
          )}

          {station.evidence.length > 0 && (
            <div className="mt-5">
              <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500">Evidence</h4>
              <ul className="mt-2 space-y-1.5">
                {station.evidence.map((e, i) => (
                  <li key={i} className="flex gap-2 text-[13px] leading-snug text-slate-700">
                    <span className="text-blue-500">&bull;</span>
                    <span>{e}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {alert?.recommended_action && (
            <div className="mt-5 rounded-lg border border-blue-200 bg-blue-50 px-3.5 py-3">
              <h4 className="text-xs font-semibold uppercase tracking-wider text-blue-700">
                Recommended action
              </h4>
              <p className="mt-1 text-[13px] leading-snug text-slate-700">{alert.recommended_action}</p>
            </div>
          )}
        </>
      )}
    </section>
  )
}
