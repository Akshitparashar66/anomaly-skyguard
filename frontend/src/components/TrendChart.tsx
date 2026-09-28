import {
  CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import {
  formatDay, formatFeedTime, formatHour, formatValue, PARAM_LABEL, type Range,
} from '../lib/stations'
import type { Params, ReadingRow } from '../lib/types'

const AXIS = { fontSize: 11, fill: '#64748b' }

/** Evenly spaced integer indices for an index-keyed X axis. */
function ticksFor(len: number, count = 6): number[] {
  if (len <= 1) return [0]
  const n = Math.min(count, len)
  return [...new Set(Array.from({ length: n }, (_, k) => Math.round((k * (len - 1)) / (n - 1))))]
}

type Point = { i: number; ts: string; value: number | null; score: number | null; flagged: boolean }

function toPoints(readings: ReadingRow[], parameter: Params): Point[] {
  return readings.map((r, i) => ({
    i, ts: r.timestamp, value: r[parameter], score: r.final_score,
    flagged: r.severity === 'High' || r.severity === 'Critical',
  }))
}

function Empty() {
  return <p className="grid h-full place-items-center text-xs text-slate-500">No readings recorded yet.</p>
}

export default function TrendChart({ readings, parameter, range }:
  { readings: ReadingRow[]; parameter: Params; range: Range }) {
  const data = toPoints(readings, parameter)
  if (data.length === 0) return <div className="h-[120px]"><Empty /></div>

  const label = (i: number) => {
    const p = data[i]
    if (!p) return ''
    return range === '24H' ? formatHour(p.ts) : formatDay(p.ts)
  }
  let lastFlag = -1
  data.forEach((p) => { if (p.flagged) lastFlag = p.i })

  return (
    <div className="h-[120px]">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 18, right: 12, bottom: 0, left: -8 }}>
          <CartesianGrid stroke="#eef2f7" vertical={false} />
          <XAxis dataKey="i" type="number" domain={[0, data.length - 1]} ticks={ticksFor(data.length)}
                 tickFormatter={label} tick={AXIS} axisLine={{ stroke: '#cbd5e1' }} tickLine={false} />
          <YAxis domain={[(min: number) => Math.floor(min - 1), (max: number) => Math.ceil(max + 1)]}
                 tick={AXIS} axisLine={false} tickLine={false} width={44} />
          <Tooltip
            contentStyle={{ fontSize: 12, borderRadius: 8, border: '1px solid #e2e8f0' }}
            labelFormatter={(i) => formatFeedTime(data[Number(i)]?.ts ?? null)}
            formatter={(v) => [formatValue(parameter, Number(v)), PARAM_LABEL[parameter]]} />
          {lastFlag >= 0 && (
            <ReferenceLine x={lastFlag} stroke="#dc2626" strokeDasharray="4 3"
              label={{ value: 'Anomaly detected', position: 'top', fill: '#dc2626', fontSize: 11 }} />
          )}
          <Line type="monotone" dataKey="value" stroke="#2563eb" strokeWidth={1.8}
                isAnimationActive={false} connectNulls
                dot={(p: { index: number; cx?: number; cy?: number; payload: Point }) =>
                  p.payload.flagged && p.cx != null && p.cy != null
                    ? <circle key={p.index} cx={p.cx} cy={p.cy} r={3.5} fill="#dc2626" stroke="#fff" strokeWidth={1.5} />
                    : <g key={p.index} />} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  )
}

/** The fused anomaly score against the band thresholds it is judged by. */
export function ScoreChart({ readings, range }: { readings: ReadingRow[]; range: Range }) {
  const data = toPoints(readings, 'temp')
  if (data.length === 0) return <div className="h-36"><Empty /></div>
  const label = (i: number) => {
    const p = data[i]
    if (!p) return ''
    return range === '24H' ? formatHour(p.ts) : formatDay(p.ts)
  }
  return (
    <div className="h-36">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: -8 }}>
          <CartesianGrid stroke="#eef2f7" vertical={false} />
          <XAxis dataKey="i" type="number" domain={[0, data.length - 1]} ticks={ticksFor(data.length, 5)}
                 tickFormatter={label} tick={AXIS} axisLine={{ stroke: '#cbd5e1' }} tickLine={false} />
          <YAxis domain={[0, 1]} ticks={[0, 0.4, 0.7, 1]} tick={AXIS} axisLine={false} tickLine={false} width={44} />
          <Tooltip
            contentStyle={{ fontSize: 12, borderRadius: 8, border: '1px solid #e2e8f0' }}
            labelFormatter={(i) => formatFeedTime(data[Number(i)]?.ts ?? null)}
            formatter={(v) => [Number(v).toFixed(2), 'Anomaly score']} />
          <ReferenceLine y={0.4} stroke="#f59e0b" strokeDasharray="4 3" />
          <ReferenceLine y={0.7} stroke="#dc2626" strokeDasharray="4 3" />
          <Line type="stepAfter" dataKey="score" stroke="#475569" strokeWidth={1.4}
                dot={false} isAnimationActive={false} connectNulls />
        </LineChart>
      </ResponsiveContainer>
    </div>
  )
}
