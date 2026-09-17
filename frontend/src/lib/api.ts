import type { AlertRow, Fault, ReadingRow, StationRow } from './types'

// In development, Vite's dev-server proxy forwards '/api' to the local
// backend and strips the prefix before forwarding (see vite.config.ts), so a
// relative path works with zero configuration. A deployed build (Vercel, or
// any static host) has no such proxy, so VITE_BACKEND_URL -- set at build
// time in the hosting dashboard, not committed -- points straight at the real
// backend: e.g. https://skyguard-backend.onrender.com, no trailing slash and
// no /api suffix, since the FastAPI app does not mount its routes under /api.
export const BACKEND = (import.meta.env.VITE_BACKEND_URL as string | undefined)
  ?.replace(/\/$/, '')
const BASE = BACKEND ?? '/api'

async function json<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  })
  if (!res.ok) {
    const body = await res.text()
    throw new Error(`${res.status} ${path}: ${body.slice(0, 200)}`)
  }
  return res.json() as Promise<T>
}

export interface AlertFilters {
  severity?: string
  station?: string
  status?: string
  since?: string
}

function query(f: AlertFilters = {}): string {
  const q = new URLSearchParams()
  for (const [k, v] of Object.entries(f)) if (v) q.set(k, v)
  const s = q.toString()
  return s ? `?${s}` : ''
}

export interface InjectBody {
  kind: string
  station_id?: string | null
  param?: string
  magnitude?: number | null
  duration_ticks?: number | null
  cluster?: string | null
}

export interface SimulatorInfo {
  faults: Fault[]
  kinds: string[]
  clusters: Record<string, string[]>
}

export const api = {
  health: () => json<Record<string, unknown>>('/health'),
  stations: () => json<StationRow[]>('/stations'),
  readings: (id: string, limit = 200) =>
    json<ReadingRow[]>(`/stations/${id}/readings?limit=${limit}`),
  alerts: (f?: AlertFilters) => json<AlertRow[]>(`/alerts${query(f)}`),
  acknowledge: (id: number) =>
    json<AlertRow>(`/alerts/${id}/acknowledge`, { method: 'POST' }),
  overrideOptions: (id: number) =>
    json<{ alert_id: number; kind: string; alert_type: string; reasons: string[] }>(
      `/alerts/${id}/override-options`),
  override: (id: number, reason: string) =>
    json<AlertRow>(`/alerts/${id}/override`, {
      method: 'POST', body: JSON.stringify({ reason }),
    }),
  inject: (body: InjectBody) =>
    json<Record<string, unknown>>('/simulator/inject', {
      method: 'POST', body: JSON.stringify(body),
    }),
  faults: () => json<SimulatorInfo>('/simulator/faults'),
  clearFault: (faultId: string) =>
    json<Record<string, unknown>>(`/simulator/faults/${faultId}`, { method: 'DELETE' }),
  resetSim: () => json<Record<string, unknown>>('/simulator/reset', { method: 'POST' }),
  // CSV is a file download, so the browser navigates to it rather than fetching.
  exportUrl: (f?: AlertFilters) => `${BASE}/alerts/export${query(f)}`,
}
