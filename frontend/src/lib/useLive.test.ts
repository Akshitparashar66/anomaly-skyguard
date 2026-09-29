import { describe, it, expect } from 'vitest'
import { liveReducer, initialLiveState, seedBaseline } from './useLive'
import type { AlertRow, StationLive, WsMessage } from './types'

const station = (id: string, sev = 'Normal'): StationLive => ({
  station_id: id, name: id, lat: 0, lng: 0, severity: sev as never,
  final_score: 0.1, confidence: 70, likely_cause: 'NORMAL', parameter: 'temp',
  temporal_score: 0, spatial_score: 0.2, cross_sensor_score: 0.1,
  evidence: [], reading: { temp: 25 },
})

const alert = (id: number, station_id = 'DEL'): AlertRow => ({
  alert_id: id, station_id, station_name: station_id, timestamp: '2024-01-01T00:00:00',
  severity: 'High', alert_type: 'Spike', parameter: 'temp', observed_value: 40,
  expected_range: '20-24C', change: '+16C', anomaly_score: 0.8,
  likely_cause: 'SENSOR MALFUNCTION', confidence: 60, evidence: [],
  recommended_action: null, acknowledged: false, status: 'open', training_signal: null,
})

describe('liveReducer', () => {
  it('seeds stations from a snapshot', () => {
    const msg: WsMessage = { type: 'snapshot', stations: [station('DEL')], faults: [] }
    expect(liveReducer(initialLiveState, msg).stations).toHaveLength(1)
  })

  it('replaces station state on each tick rather than appending', () => {
    let s = liveReducer(initialLiveState, {
      type: 'tick', tick: 1, timestamp: null,
      stations: [station('DEL'), station('JAI')], alerts: [], faults: [],
    })
    s = liveReducer(s, {
      type: 'tick', tick: 2, timestamp: null,
      stations: [station('DEL', 'High'), station('JAI')], alerts: [], faults: [],
    })
    expect(s.stations).toHaveLength(2)
    expect(s.stations.find((x) => x.station_id === 'DEL')!.severity).toBe('High')
    expect(s.tick).toBe(2)
  })

  it('accumulates alerts across ticks', () => {
    let s = liveReducer(initialLiveState, {
      type: 'tick', tick: 1, timestamp: null, stations: [], alerts: [alert(1)], faults: [],
    })
    s = liveReducer(s, {
      type: 'tick', tick: 2, timestamp: null, stations: [], alerts: [alert(2)], faults: [],
    })
    expect(s.alerts.map((a) => a.alert_id)).toEqual([2, 1])
  })

  it('updates an existing alert in place when the backend escalates it', () => {
    let s = liveReducer(initialLiveState, {
      type: 'tick', tick: 1, timestamp: null, stations: [], alerts: [alert(1)], faults: [],
    })
    s = liveReducer(s, {
      type: 'tick', tick: 2, timestamp: null, stations: [],
      alerts: [{ ...alert(1), severity: 'Critical', anomaly_score: 0.95 }], faults: [],
    })
    expect(s.alerts).toHaveLength(1)
    expect(s.alerts[0].severity).toBe('Critical')
  })

  it('merges an out-of-band alerts message, which arrives after its tick', () => {
    // The backend broadcasts the tick immediately and persists afterwards, so
    // alerts raised by that write land on a separate message.
    let s = liveReducer(initialLiveState, {
      type: 'tick', tick: 5, timestamp: null,
      stations: [station('DEL')], alerts: [], faults: [],
    })
    s = liveReducer(s, { type: 'alerts', alerts: [alert(9)], faults: [] })
    expect(s.alerts.map((x) => x.alert_id)).toEqual([9])
    expect(s.tick).toBe(5)
    expect(s.stations).toHaveLength(1)
  })

  it('caps the alert buffer so a long demo cannot grow it without bound', () => {
    let s = initialLiveState
    for (let i = 1; i <= 260; i++) {
      s = liveReducer(s, {
        type: 'tick', tick: i, timestamp: null, stations: [], alerts: [alert(i)], faults: [],
      })
    }
    expect(s.alerts.length).toBeLessThanOrEqual(200)
    expect(s.alerts[0].alert_id).toBe(260)
  })
})

describe('seedBaseline', () => {
  const ok = (ids: number[]): PromiseSettledResult<AlertRow[]> =>
    ({ status: 'fulfilled', value: ids.map((i) => alert(i)) })

  it('is the highest id across every backfilled status', () => {
    expect(seedBaseline([ok([3, 9]), ok([12])])).toBe(12)
  })

  it('is zero when the backend answered with no alerts', () => {
    expect(seedBaseline([ok([]), ok([])])).toBe(0)
  })

  it('is unknown when the backfill was refused, so nothing counts as new', () => {
    // A CORS rejection used to make this 0, and "8 since 11:23" followed.
    expect(seedBaseline([ok([3]), { status: 'rejected', reason: new Error('400') }])).toBeNull()
  })
})
