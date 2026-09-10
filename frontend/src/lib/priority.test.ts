import { describe, it, expect } from 'vitest'
import { alertPriority, sortByPriority, SEVERITY_WEIGHT } from './priority'
import type { AlertRow } from './types'

const a = (over: Partial<AlertRow>): AlertRow => ({
  alert_id: 1, station_id: 'DEL', station_name: 'Delhi',
  timestamp: '2024-01-01T00:00:00', severity: 'Suspicious', alert_type: 'Spike',
  parameter: 'temp', observed_value: 30, expected_range: null, change: null,
  anomaly_score: 0.5, likely_cause: 'SENSOR MALFUNCTION', confidence: 60,
  evidence: [], recommended_action: null, acknowledged: false,
  status: 'open', training_signal: null, ...over,
})

describe('alertPriority', () => {
  it('weights severity above confidence', () => {
    expect(SEVERITY_WEIGHT.Critical).toBe(4)
    expect(SEVERITY_WEIGHT.High).toBe(3)
    expect(SEVERITY_WEIGHT.Suspicious).toBe(2)
  })

  it('multiplies confidence by severity weight', () => {
    expect(alertPriority(a({ severity: 'Critical', confidence: 60 }))).toBe(240)
  })

  it('ranks a low-confidence Critical above a high-confidence Suspicious', () => {
    // Real backend behaviour: confidence measures distance from a band
    // boundary, so Critical alerts often report LOWER confidence.
    const critical = a({ alert_id: 1, severity: 'Critical', confidence: 57.5 })
    const suspicious = a({ alert_id: 2, severity: 'Suspicious', confidence: 95 })
    expect(sortByPriority([suspicious, critical])[0].alert_id).toBe(1)
  })
})

describe('sortByPriority', () => {
  it('is not recency ordering', () => {
    const older = a({ alert_id: 1, severity: 'Critical', confidence: 70,
                      timestamp: '2024-01-01T00:00:00' })
    const newer = a({ alert_id: 2, severity: 'Suspicious', confidence: 70,
                      timestamp: '2024-06-01T00:00:00' })
    expect(sortByPriority([older, newer])[0].alert_id).toBe(1)
  })

  it('floats open alerts above resolved ones regardless of score', () => {
    const closed = a({ alert_id: 1, severity: 'Critical', confidence: 90,
                       status: 'overridden' })
    const open = a({ alert_id: 2, severity: 'Suspicious', confidence: 50,
                     status: 'open' })
    expect(sortByPriority([closed, open])[0].alert_id).toBe(2)
  })

  it('does not mutate its input', () => {
    const list = [a({ alert_id: 1, severity: 'Suspicious' }),
                  a({ alert_id: 2, severity: 'Critical' })]
    sortByPriority(list)
    expect(list[0].alert_id).toBe(1)
  })
})
