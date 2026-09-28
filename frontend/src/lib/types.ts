import type { Severity } from './theme'

/** Everything a reading carries. The first three are the only ones scored --
 *  SIH26073's "using only" set -- and the only ones the dashboard charts. */
export type Params = 'temp' | 'humidity' | 'pressure' | 'rainfall'

export type AlertType =
  | 'Spike' | 'Drift' | 'Stuck' | 'Corruption' | 'Comm-failure' | 'Regional-event'

/** One station inside a WebSocket tick. */
export interface StationLive {
  station_id: string
  name: string
  lat: number
  lng: number
  severity: Severity
  final_score: number
  /** True until the station's rolling window has filled. Scores before that are
   *  computed against a window too short to contain a diurnal cycle. */
  warming_up?: boolean
  confidence: number
  likely_cause: string
  parameter: Params
  temporal_score: number
  spatial_score: number
  cross_sensor_score: number
  evidence: string[]
  reading: Partial<Record<Params, number | null>>
}

/** GET /stations -- adds persisted fields the socket does not carry. */
export interface StationRow {
  station_id: string
  name: string
  lat: number
  lng: number
  cluster_id: string | null
  health_score: number
  data_quality: number
  health_trend?: number | null
  degradation_state?: string | null
  predicted_maintenance_at?: string | null
  neighbors: string[]
  severity: Severity
  warming_up?: boolean
  final_score: number
  likely_cause: string
  latest: Partial<Record<Params, number | null>>
}

/** One channel's part in the fused score, as the backend attributes it. */
export interface Contribution {
  channel: 'temporal' | 'spatial' | 'cross_sensor'
  score: number
  weight: number
  contribution: number
  share: number
}

export interface HealthInfo {
  status: string
  scoring_enabled: boolean
  source: string
  ticks: number
  active_faults: number
  calibration?: { bootstrapped: boolean; adapted_to_live_data: boolean }
  live_clients?: number
}

export interface AlertRow {
  alert_id: number
  station_id: string
  station_name: string | null
  timestamp: string
  severity: Severity
  alert_type: AlertType
  parameter: Params
  observed_value: number | null
  expected_range: string | null
  change: string | null
  anomaly_score: number
  likely_cause: string
  confidence: number
  evidence: string[]
  recommended_action: string | null
  acknowledged: boolean
  /** 'resolved' is set by the backend when the condition clears on its own;
   *  'overridden' is a human decision. Both are closed. */
  status: 'open' | 'acknowledged' | 'overridden' | 'resolved'
  training_signal: string | null
  priority?: number
  /** Only on REST responses; alerts pushed over the socket omit it. */
  is_sensor_fault?: boolean
  contributions?: Contribution[]
}

export interface ReadingRow {
  reading_id: number
  timestamp: string
  temp: number | null
  humidity: number | null
  pressure: number | null
  rainfall: number | null
  final_score: number | null
  severity: Severity | null
}

export interface Fault {
  fault_id: string
  kind: string
  station_id: string
  param: string
  magnitude: number
  ticks: number
  duration_ticks: number | null
  created_at: string
}

export type WsMessage =
  /** Not from the socket: a one-off REST backfill of alerts already open when
   *  this client connected. Shares the reducer so merging stays in one place. */
  | { type: 'seed'; alerts: AlertRow[] }
  | { type: 'snapshot'; stations: StationLive[]; faults: Fault[] }
  | { type: 'tick'; tick: number; timestamp: string | null
      stations: StationLive[]; alerts: AlertRow[]; faults: Fault[] }
  /** Alerts arrive on their own message because the backend persists off the
   *  critical path -- the tick that produced them is broadcast first so the
   *  dashboard never waits on a database write. */
  | { type: 'alerts'; alerts: AlertRow[]; faults: Fault[] }

export interface LiveState {
  tick: number
  timestamp: string | null
  stations: StationLive[]
  alerts: AlertRow[]
  faults: Fault[]
}
