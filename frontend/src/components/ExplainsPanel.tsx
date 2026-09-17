import { causeLabel } from '../lib/theme'
import type { StationLive } from '../lib/types'

// Fixed by the spec: these three have no cluster neighbours, so their spatial
// channel is pinned at 0.5 and carries no information.
const ISOLATED = new Set(['BHO', 'CCU', 'MAA'])

function Bar({ label, value, note }:
  { label: string; value: number; note?: string }) {
  return (
    <div>
      <div className="flex items-baseline justify-between text-xs font-semibold">
        <span className="text-slate-500">{label}</span>
        <span className="tabular-nums text-slate-800">{value.toFixed(2)}</span>
      </div>
      <div className="mt-1.5 h-2 rounded-full bg-slate-100">
        <div className="h-2 rounded-full bg-accent-500"
             style={{ width: `${Math.min(100, value * 100)}%` }} />
      </div>
      {note && <p className="mt-1 text-[10px] font-medium text-slate-400">{note}</p>}
    </div>
  )
}

export default function ExplainsPanel({ station }: { station: StationLive }) {
  const isolated = ISOLATED.has(station.station_id)
  return (
    <section>
      <h3 className="text-sm font-bold uppercase tracking-wider text-slate-400">
        SkyGuard Explains
      </h3>

      <p className="mt-3 text-base font-semibold text-slate-800">
        {causeLabel(station.likely_cause)}
      </p>
      {/* Never render confidence as a bare quality bar: it measures distance
          from a band boundary, so a Critical alert reports a LOWER number than
          a calm station and would read as "less reliable". */}
      <p className="mt-1 text-xs font-medium text-slate-400">
        score {station.final_score.toFixed(2)} &middot;{' '}
        {station.confidence.toFixed(0)}% boundary confidence
      </p>

      <div className="mt-5 space-y-4">
        <Bar label="Temporal (own history)" value={station.temporal_score} />
        <Bar label="Spatial (vs neighbours)" value={station.spatial_score}
             note={isolated ? 'No neighbours - held neutral at 0.50' : undefined} />
        <Bar label="Cross-sensor (physical consistency)"
             value={station.cross_sensor_score} />
      </div>

      {station.evidence.length > 0 && (
        <>
          <h4 className="mt-6 text-xs font-bold uppercase tracking-wider text-slate-400">
            Evidence
          </h4>
          <ul className="mt-3 space-y-2">
            {station.evidence.map((e, i) => (
              <li key={i} className="flex gap-2 text-xs font-medium leading-snug text-slate-600">
                <span className="text-accent-500">&bull;</span>
                <span>{e}</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  )
}
