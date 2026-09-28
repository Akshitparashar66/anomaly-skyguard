import type { Params, StationLive } from './types'

export interface StationMeta {
  id: string
  name: string
  region: string
  lat: number
  lng: number
  cluster: 'NW' | 'WC' | null
}

// Mirrors backend config.STATIONS. Listed here so the map can place a station
// that has dropped off the live feed, which is exactly when it matters most.
export const STATIONS: StationMeta[] = [
  { id: 'DEL', name: 'Delhi',      region: 'Delhi',          lat: 28.6139, lng: 77.2090, cluster: 'NW' },
  { id: 'JAI', name: 'Jaipur',     region: 'Rajasthan',      lat: 26.9124, lng: 75.7873, cluster: 'NW' },
  { id: 'CHD', name: 'Chandigarh', region: 'Chandigarh',     lat: 30.7333, lng: 76.7794, cluster: 'NW' },
  { id: 'BOM', name: 'Mumbai',     region: 'Maharashtra',    lat: 19.0760, lng: 72.8777, cluster: 'WC' },
  { id: 'PNQ', name: 'Pune',       region: 'Maharashtra',    lat: 18.5204, lng: 73.8567, cluster: 'WC' },
  { id: 'BHO', name: 'Bhopal',     region: 'Madhya Pradesh', lat: 23.2599, lng: 77.4126, cluster: null },
  { id: 'CCU', name: 'Kolkata',    region: 'West Bengal',    lat: 22.5726, lng: 88.3639, cluster: null },
  { id: 'MAA', name: 'Chennai',    region: 'Tamil Nadu',     lat: 13.0827, lng: 80.2707, cluster: null },
]

export const STATION_BY_ID: Record<string, StationMeta> =
  Object.fromEntries(STATIONS.map((s) => [s.id, s]))

// No cluster neighbours, so the spatial channel is pinned at a neutral 0.5.
export const ISOLATED = new Set(STATIONS.filter((s) => !s.cluster).map((s) => s.id))

// The three SIH26073 parameters -- the only ones the backend scores.
export const SCORED: Params[] = ['temp', 'humidity', 'pressure']

export const PARAM_LABEL: Record<Params, string> = {
  temp: 'Temperature', humidity: 'Humidity', pressure: 'Pressure', rainfall: 'Rainfall',
}

export const UNIT: Record<Params, string> = {
  temp: '°C', humidity: '%', pressure: 'hPa', rainfall: 'mm',
}

export type Range = '24H' | '7D' | '30D'

/** The archive is hourly, so a chart range is a reading count. */
export const RANGE_LIMIT: Record<Range, number> = { '24H': 24, '7D': 168, '30D': 720 }

export function formatValue(p: Params, v: number | null | undefined): string {
  if (v == null) return '--'
  return `${v.toFixed(1)} ${UNIT[p]}`
}

/** Not reporting = dropped off the feed, or on it with nothing measured. */
export function isReporting(s: StationLive | undefined): boolean {
  if (!s || s.likely_cause === 'COMMUNICATION FAILURE') return false
  return SCORED.some((p) => s.reading[p] != null)
}

const IST = 'Asia/Kolkata'
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/**
 * Milliseconds for a backend timestamp. One with no offset is UTC: the replay
 * clock is ERA5's, and the socket sends it naive while the REST endpoints add
 * +00:00. Parsed as-is, a naive string is read as browser-local time and every
 * feed time on the page shifts by the viewer's UTC offset.
 */
export function parseTs(iso: string): number {
  return Date.parse(/(z|[+-]\d\d:?\d\d)$/i.test(iso) ? iso : `${iso}Z`)
}

const IST_PARTS = new Intl.DateTimeFormat('en-GB', {
  timeZone: IST, year: 'numeric', month: 'numeric', day: '2-digit',
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
})

// Assembled by hand: ICU now spells September "Sept" under en-GB.
function ist(ms: number) {
  const p = Object.fromEntries(IST_PARTS.formatToParts(new Date(ms)).map((x) => [x.type, x.value]))
  return { day: p.day, month: MONTHS[Number(p.month) - 1], year: p.year, time: `${p.hour}:${p.minute}` }
}

export function formatClock(d: Date): string {
  const t = ist(d.getTime())
  return `${t.day} ${t.month} ${t.year}, ${t.time} IST`
}

/** A replay timestamp: the hour of archive data the feed is currently on. */
export function formatFeedTime(iso: string | null, withYear = false): string {
  if (!iso) return '--'
  const t = ist(parseTs(iso))
  return `${t.day} ${t.month}${withYear ? ` ${t.year}` : ''}, ${t.time} IST`
}

export function formatHour(iso: string): string {
  return new Date(parseTs(iso)).toLocaleTimeString('en-US',
    { hour: 'numeric', minute: '2-digit', timeZone: IST }).toLowerCase()
}

export function formatDay(iso: string): string {
  const t = ist(parseTs(iso))
  return `${t.day} ${t.month}`
}

/**
 * How long before the feed's current hour an alert was raised, in feed time.
 * The replay advances an hour of archive per tick, so wall-clock age would
 * read "seconds ago" for something six archive-hours old. Returns null when
 * the tape has looped behind the alert, where a relative age means nothing.
 */
export function feedAgo(iso: string, nowIso: string | null): string | null {
  if (!nowIso) return null
  const mins = Math.round((parseTs(nowIso) - parseTs(iso)) / 60_000)
  if (!Number.isFinite(mins) || mins < 0) return null
  if (mins < 1) return 'this hour'
  if (mins < 60) return `${mins} min ago`
  const hours = Math.round(mins / 60)
  if (hours < 48) return `${hours} h ago`
  return `${Math.round(hours / 24)} d ago`
}
