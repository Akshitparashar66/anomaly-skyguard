import { causeLabel } from '../lib/theme'
import type { StationLive } from '../lib/types'

// Fixed by the spec: these three have no cluster neighbours, so their spatial
// channel is pinned at 0.5 and carries no information.
const ISOLATED = new Set(['BHO', 'CCU', 'MAA'])

function Bar({ label, value, note }:
  { label: string; value: number; note?: string }) {
  return (
    <div>
      <div className="flex items-baseline justify-between text-[11px]">
        <span className="text-slate-500">{label}</span>
        <span className="tabular-nums font-medium text-navy-800">{value.toFixed(2)}</span>
      </div>
      <div className="mt-1 h-1.5 rounded bg-slate-200">
        <div className="h-1.5 rounded bg-teal-700"
             style={{ width: `${Math.min(100, value * 100)}%` }} />
      </div>
      {note && <p className="mt-0.5 text-[10px] text-slate-500">{note}</p>}
    </div>
  )
}

export default function ExplainsPanel({ station }: { station: StationLive }) {
  const isolated = ISOLATED.has(station.station_id)
  return (
    <section className="rounded border border-slate-200 bg-white p-3">
      <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
        SkyGuard Explains
      </h3>

      <p className="mt-2 text-sm font-medium text-navy-800">
        {causeLabel(station.likely_cause)}
      </p>
      {/* Never render confidence as a bare quality bar: it measures distance
          from a band boundary, so a Critical alert reports a LOWER number than
          a calm station and would read as "less reliable". */}
      <p className="text-[11px] text-slate-500">
        score {station.final_score.toFixed(2)} &middot;{' '}
        {station.confidence.toFixed(0)}% boundary confidence
      </p>

      <div className="mt-3 space-y-2.5">
        <Bar label="Temporal (own history)" value={station.temporal_score} />
        <Bar label="Spatial (vs neighbours)" value={station.spatial_score}
             note={isolated ? 'No neighbours - held neutral at 0.50' : undefined} />
        <Bar label="Cross-sensor (physical consistency)"
             value={station.cross_sensor_score} />
      </div>

      {station.evidence.length > 0 && (
        <>
          <h4 className="mt-4 text-[11px] font-semibold uppercase tracking-wide
                         text-slate-500">
            Evidence
          </h4>
          <ul className="mt-1 space-y-1">
            {station.evidence.map((e, i) => (
              <li key={i} className="flex gap-1.5 text-[11px] leading-snug text-navy-700">
                <span className="text-slate-400">&bull;</span>
                <span>{e}</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  )
}
