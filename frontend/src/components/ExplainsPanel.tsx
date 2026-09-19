import { causeLabel } from '../lib/theme'
import type { StationLive } from '../lib/types'

// Fixed by the spec: these three have no cluster neighbours, so their spatial
// channel is pinned at 0.5 and carries no information.
const ISOLATED = new Set(['BHO', 'CCU', 'MAA'])

// Stated as a percentage rather than drawn as a filled bar. A bar invites the
// reader to compare lengths, and these three are not commensurable: each channel
// is calibrated against its own clean spread, so a spatial 0.50 and a temporal
// 0.50 are the same percentile of different distributions, not the same amount
// of anything.
function Channel({ label, value, note }:
  { label: string; value: number; note?: string }) {
  return (
    <div className="flex items-baseline justify-between gap-4 border-b border-slate-100 pb-2">
      <div>
        <span className="text-xs font-semibold text-slate-500">{label}</span>
        {note && <p className="mt-0.5 text-[10px] font-medium text-slate-400">{note}</p>}
      </div>
      <span className="text-sm font-bold tabular-nums text-slate-800">
        {(value * 100).toFixed(0)}%
      </span>
    </div>
  )
}

export default function ExplainsPanel({ station }: { station: StationLive }) {
  const isolated = ISOLATED.has(station.station_id)
  return (
    <section>
      <h3 title="Recomputed every tick -- one synchronised snapshot of all 8 stations. The spatial channel needs neighbour values from the same instant, so all three numbers are re-derived together rather than drifting independently."
        className="cursor-help text-sm font-bold uppercase tracking-wider text-slate-400">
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

      <div className="mt-5 space-y-3">
        <Channel label="Temporal (own history)" value={station.temporal_score} />
        <Channel label="Spatial (vs neighbours)" value={station.spatial_score}
          note={isolated ? 'No neighbours - held neutral at 50%' : undefined} />
        <Channel label="Cross-sensor (physical consistency)"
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

      {/* The one line to read if you read nothing else: what the detector
          concluded, and how far that conclusion sits from the nearest band
          boundary. Everything above is the working. */}
      <p className="mt-6 rounded-2xl bg-slate-50 px-4 py-3 text-xs font-semibold leading-snug text-slate-700">
        Verdict: {causeLabel(station.likely_cause)} at{' '}
        {station.confidence.toFixed(0)}% confidence.
      </p>
    </section>
  )
}
