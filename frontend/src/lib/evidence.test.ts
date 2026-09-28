import { describe, it, expect } from 'vitest'
import { evidenceTags, isSensorFault, reasoningLines } from './evidence'
import type { AlertRow } from './types'

const a = (over: Partial<AlertRow>): AlertRow => ({
  alert_id: 1, station_id: 'DEL', station_name: 'Delhi',
  timestamp: '2024-09-04T16:00:00+00:00', severity: 'High', alert_type: 'Spike',
  parameter: 'temp', observed_value: 40, expected_range: '20-24C', change: '+16C',
  anomaly_score: 0.9, likely_cause: 'SENSOR MALFUNCTION', confidence: 60,
  evidence: [], recommended_action: null, acknowledged: false,
  status: 'open', training_signal: null, ...over,
})

describe('isSensorFault', () => {
  it('trusts the backend flag when the REST payload carries it', () => {
    expect(isSensorFault(a({ is_sensor_fault: false }))).toBe(false)
  })

  it('derives it from the cause for alerts pushed over the socket', () => {
    expect(isSensorFault(a({ likely_cause: 'POSSIBLE STUCK SENSOR' }))).toBe(true)
    expect(isSensorFault(a({ likely_cause: 'POTENTIAL GENUINE METEOROLOGICAL EVENT' }))).toBe(false)
    expect(isSensorFault(a({ likely_cause: 'SUSPICIOUS - MONITOR' }))).toBe(false)
  })
})

describe('evidenceTags', () => {
  it('reads the spatial verdict from the engine, not from the neutral 0.5', () => {
    // 0.5 is also what a station scores when its neighbours never reported;
    // only the evidence sentence says which case this is.
    const tags = evidenceTags(a({
      evidence: ['neighbours did not report this reading - spatial evidence unavailable, cross-sensor consistency used instead'],
      contributions: [{ channel: 'spatial', score: 0.5, weight: 0.3, contribution: 0.15, share: 0.3 }],
    }))
    expect(tags).toContain('No neighbour data')
    expect(tags).not.toContain('Neighbours agree')
  })

  it('names the shape and both consistency checks for a clustered fault', () => {
    const tags = evidenceTags(a({
      alert_type: 'Drift',
      evidence: ['vs Jaipur, Chandigarh: neighbours did NOT move with it (spatial 0.91)'],
      contributions: [{ channel: 'cross_sensor', score: 0.8, weight: 0.3, contribution: 0.24, share: 0.3 }],
    }))
    expect(tags).toEqual(['Gradual drift', 'Neighbours disagree', 'Cross-sensor inconsistent'])
  })

  it('falls back to the evidence line for the cross-sensor score', () => {
    const tags = evidenceTags(a({
      station_id: 'CCU',
      evidence: ['no cluster neighbours - spatial evidence unavailable',
                 'other sensors imply pressure should read 1001.0hPa (cross-sensor 0.07)'],
    }))
    expect(tags).toEqual(['Sudden spike', 'No neighbours', 'Cross-sensor consistent'])
  })
})

describe('reasoningLines', () => {
  it('drops the attribution bookkeeping and capitalises each line', () => {
    expect(reasoningLines([
      'temporal deviation scores 1.00',
      'temporal evidence accounts for 96% of the fused score (0.40 weight x 1.00)',
    ])).toEqual(['Temporal deviation scores 1.00'])
  })
})
