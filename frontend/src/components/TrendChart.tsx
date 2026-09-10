import {
  CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer,
  Tooltip, XAxis, YAxis,
} from 'recharts'
import type { Params, ReadingRow } from '../lib/types'

const LABEL: Record<Params, string> = {
  temp: 'Temperature (C)', humidity: 'Humidity (%)', pressure: 'Pressure (hPa)',
  wind_speed: 'Wind speed (km/h)', wind_dir: 'Wind direction (deg)',
  rainfall: 'Rainfall (mm)',
}

export default function TrendChart({ readings, parameter }:
  { readings: ReadingRow[]; parameter: Params }) {
  const data = readings.map((r) => ({
    t: new Date(r.timestamp).toLocaleString('en-IN',
      { day: '2-digit', month: 'short', hour: '2-digit' }),
    value: r[parameter],
    score: r.final_score,
  }))

  if (data.length === 0) {
    return <p className="py-8 text-center text-xs text-slate-500">
      No readings recorded yet.
    </p>
  }

  return (
    <div className="h-56">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 6, right: 8, bottom: 0, left: -18 }}>
          <CartesianGrid stroke="#e2e8f0" strokeDasharray="3 3" vertical={false} />
          <XAxis dataKey="t" tick={{ fontSize: 10, fill: '#64748b' }}
                 interval="preserveStartEnd" minTickGap={40} />
          <YAxis yAxisId="v" tick={{ fontSize: 10, fill: '#64748b' }}
                 domain={['auto', 'auto']} />
          <YAxis yAxisId="s" orientation="right" domain={[0, 1]} hide />
          <Tooltip
            contentStyle={{ fontSize: 11, borderRadius: 4, border: '1px solid #e2e8f0' }}
            labelStyle={{ color: '#64748b' }} />
          {/* The Suspicious threshold, so the score line reads against the band. */}
          <ReferenceLine yAxisId="s" y={0.4} stroke="#d97706"
                         strokeDasharray="4 3" strokeWidth={1} />
          <Line yAxisId="v" type="monotone" dataKey="value" name={LABEL[parameter]}
                stroke="#0e7490" strokeWidth={1.8} dot={false} isAnimationActive={false} />
          <Line yAxisId="s" type="monotone" dataKey="score" name="anomaly score"
                stroke="#b91c1c" strokeWidth={1} dot={false}
                strokeDasharray="2 2" isAnimationActive={false} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  )
}
