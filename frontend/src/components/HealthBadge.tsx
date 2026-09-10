export default function HealthBadge({ score }: { score: number }) {
  const tone =
    score >= 85 ? 'text-healthy-700 bg-healthy-700/10'
    : score >= 60 ? 'text-amber-700 bg-amber-600/10'
    : 'text-danger-700 bg-danger-700/10'
  return (
    <span className={`inline-flex items-baseline gap-1 rounded px-1.5 py-0.5
                      text-[11px] font-medium ${tone}`}
          title="Sensor health score (0-100)">
      <span className="tabular-nums">{score.toFixed(0)}</span>
      <span className="opacity-60">health</span>
    </span>
  )
}
