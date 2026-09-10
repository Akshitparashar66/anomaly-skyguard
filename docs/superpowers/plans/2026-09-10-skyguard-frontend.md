# SkyGuard Frontend Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the three consolidated SkyGuard pages — Dashboard, Simulator, Reports — against the FastAPI backend that is already running and verified.

**Architecture:** A Vite + React SPA. One WebSocket connection to `/live` feeds a single reducer that owns all live state (stations, alerts, active faults); every component reads from that one store rather than polling. REST is used only for actions and for history the socket does not carry. Pure logic (alert ordering, severity mapping, override vocabulary) lives in plain `.ts` modules so it can be unit-tested without rendering anything.

**Tech Stack:** React 18, TypeScript, Vite 5, Tailwind 3.4, React Leaflet 4, Recharts 2, Vitest + React Testing Library.

**Spec:** `claude.md` (repo root) — sections "Frontend pages", "Style guardrails", "Operator actions", "Confidence-Aware Alert Prioritization", "Data model", "API".

---

## Global Constraints

- **Node 22.19.0 / npm 10.9.3** are installed and confirmed working.
- **Exactly three pages.** Dashboard, Simulator, Reports. Never add a fourth, never resurrect Settings. Station browsing happens through the map — there is no Stations list view.
- **Style guardrails, enforced literally:** deep navy, slate grey, white/off-white, muted teal/blue, amber (warning), muted red (critical), muted green (healthy). **No neon gradients, no glassmorphism, no glowing cards.** Professional govt/scientific look. Any `backdrop-blur`, `shadow-*-500/50`, or saturated gradient is a spec violation.
- **Backend base URL:** `http://localhost:8000`. WebSocket: `ws://localhost:8000/live`. Vite proxies both (Task 1).
- **Eight RCA verdict strings** the UI must handle — from `likely_cause`:
  `NORMAL`, `SUSPICIOUS - MONITOR`, `SENSOR MALFUNCTION`, `POTENTIAL GENUINE METEOROLOGICAL EVENT`, `UNCERTAIN - OPERATOR REVIEW`, `POSSIBLE STUCK SENSOR`, `COMMUNICATION FAILURE`, `DATA CORRUPTION`.
- **Six anomaly shapes** — from `alert_type`: `Spike`, `Drift`, `Stuck`, `Corruption`, `Comm-failure`, `Regional-event`.
- **Severity bands:** `Normal`, `Suspicious`, `High`, `Critical` (exact capitalisation).
- **Override vocabulary is server-authoritative.** Never hardcode the reason lists. Always `GET /alerts/{id}/override-options` and render what it returns. The server rejects a reason that does not match the alert's shape.
- **Pinned dependency versions** (do not use `latest` — React Leaflet 5 requires React 19 and will break):
  ```
  react@18.3.1  react-dom@18.3.1  react-router-dom@6.26.2
  leaflet@1.9.4  react-leaflet@4.2.1  @types/leaflet@1.9.12
  recharts@2.12.7
  tailwindcss@3.4.17  postcss@8.4.47  autoprefixer@10.4.20
  vite@5.4.10  @vitejs/plugin-react@4.3.3  typescript@5.6.3
  vitest@2.1.4  jsdom@25.0.1
  @testing-library/react@16.0.1  @testing-library/jest-dom@6.6.2  @testing-library/user-event@14.5.2
  ```

## Known backend quirks the frontend must accommodate

These are real, measured, and not frontend bugs. Do not "fix" them in the UI.

1. **`confidence` is inversely related to severity at the extremes.** It measures distance from the nearest band boundary, so a Critical alert scoring 0.925 reports 57.5% while a Normal station reports 73.3%. USP 9 sorting (`confidence × severity_weight`) still works because severity_weight dominates (Critical=4 vs Normal=1), but **never render confidence as a standalone quality bar** — it will read as "the Critical alert is less certain than the calm station". Always show it adjacent to severity, labelled "boundary confidence".
2. **First ~30 ticks after backend start are noisy.** The 24-reading rolling window is still filling, so stations show inflated Suspicious. Steady state on clean data is 90.8% Normal / 9.2% Suspicious / 0% High / 0% Critical. The Dashboard must show a "warming up" state for the first 30 ticks rather than a wall of amber.
3. **`Alert.to_dict()` returns `station_name: null`.** The `/alerts` endpoint and the WebSocket both patch the real name in before sending. Trust the field from those two sources; do not look it up client-side.
4. **The WebSocket sends `{type:"snapshot"}` once on connect**, then `{type:"tick"}` repeatedly. Handle both.
5. **`/live` calls `ws.receive_text()` in a loop.** The client must send a keepalive string periodically or the server will not notice a dead connection promptly. Send `"ping"` every 25s.

---

## File Structure

```
frontend/
  index.html
  package.json
  vite.config.ts                  proxy /api and /live to :8000
  tsconfig.json  tsconfig.node.json
  tailwind.config.js  postcss.config.js
  src/
    main.tsx                      React root + router
    App.tsx                       shell: nav bar + <Outlet/>
    index.css                     tailwind directives + leaflet css import
    setupTests.ts                 jest-dom matchers

    lib/
      types.ts                    every API payload shape
      theme.ts                    severity/cause -> colour tokens  (pure)
      priority.ts                 USP 9 ordering                    (pure)
      api.ts                      REST client
      useLive.ts                  WebSocket hook + reducer
      useAlertSound.ts            severity-differentiated WebAudio beep

    components/
      SeverityBadge.tsx           severity pill
      HealthBadge.tsx             0-100 health dot + number
      KpiCards.tsx                4 top-line metrics
      StationMap.tsx              React Leaflet, 8 markers
      AlertPanel.tsx              live feed, priority-ordered
      TrendChart.tsx              Recharts multi-series
      ExplainsPanel.tsx           SkyGuard Explains (3 scores + evidence)
      StationDetail.tsx           composes TrendChart + ExplainsPanel

    pages/
      Dashboard.tsx               map + KPIs + alerts + detail
      Simulator.tsx               station picker + scenario buttons
      Reports.tsx                 table + filters + CSV + ack/override
```

**Why this split:** `lib/` holds everything testable without a DOM — that is where the plan's tests concentrate. `components/` are presentational and take props; only `pages/` reach into the live store. Files that change together (a component and its styling) stay together; nothing is split by technical layer alone.

---

### Task 1: Scaffold, theme tokens, test harness

**Files:**
- Create: `frontend/package.json`, `frontend/vite.config.ts`, `frontend/tsconfig.json`, `frontend/tsconfig.node.json`, `frontend/tailwind.config.js`, `frontend/postcss.config.js`, `frontend/index.html`, `frontend/src/main.tsx`, `frontend/src/App.tsx`, `frontend/src/index.css`, `frontend/src/setupTests.ts`, `frontend/src/lib/theme.ts`
- Test: `frontend/src/lib/theme.test.ts`

**Interfaces:**
- Consumes: nothing (first task)
- Produces: `severityColor(s: Severity): {bg: string; text: string; dot: string}`, `causeLabel(cause: string): string`, `SEVERITY_ORDER: Severity[]`

- [ ] **Step 1: Create the Vite project and install pinned dependencies**

```bash
cd C:/Users/akshi/OneDrive/Desktop/Skyguard
npm create vite@5.5.2 frontend -- --template react-ts
cd frontend
npm install react@18.3.1 react-dom@18.3.1 react-router-dom@6.26.2 \
  leaflet@1.9.4 react-leaflet@4.2.1 recharts@2.12.7
npm install -D vite@5.4.10 @vitejs/plugin-react@4.3.3 typescript@5.6.3 \
  @types/leaflet@1.9.12 tailwindcss@3.4.17 postcss@8.4.47 \
  autoprefixer@10.4.20 vitest@2.1.4 jsdom@25.0.1 \
  @testing-library/react@16.0.1 @testing-library/jest-dom@6.6.2 \
  @testing-library/user-event@14.5.2
```

The scaffold ships its own vite, react plugin and typescript; re-installing
pins the exact set this plan was written and type-checked against.

- [ ] **Step 2: Write `frontend/tailwind.config.js` with the spec palette**

Only these colours exist. If a component needs a colour that is not here, it is off-spec.

```js
/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        navy:   { 900: '#0b1220', 800: '#0f172a', 700: '#1e293b', 600: '#334155' },
        slate:  { 500: '#64748b', 400: '#94a3b8', 200: '#e2e8f0', 50: '#f8fafc' },
        teal:   { 700: '#0e7490', 600: '#0891b2' },
        amber:  { 700: '#b45309', 600: '#d97706' },
        danger: { 700: '#b91c1c', 600: '#c2410c' },
        healthy:{ 700: '#15803d', 600: '#16a34a' },
      },
      fontFamily: { sans: ['Inter', 'Segoe UI', 'system-ui', 'sans-serif'] },
    },
  },
  plugins: [],
}
```

- [ ] **Step 3: Write `frontend/postcss.config.js`**

```js
export default { plugins: { tailwindcss: {}, autoprefixer: {} } }
```

- [ ] **Step 4: Write `frontend/src/index.css`**

```css
@import 'leaflet/dist/leaflet.css';
@tailwind base;
@tailwind components;
@tailwind utilities;

html, body, #root { height: 100%; }
body { @apply bg-slate-50 text-navy-800 font-sans antialiased; }

/* Leaflet paints its own attribution bar; tone it to the palette. */
.leaflet-container { @apply bg-navy-700; }
.leaflet-control-attribution { @apply text-[10px] text-slate-500 bg-slate-50/90; }
```

- [ ] **Step 5: Write `frontend/vite.config.ts` with backend proxy and test config**

The proxy means every fetch in the app uses a relative path — no CORS handling, no base-URL constant to change between dev and demo.

```ts
// defineConfig must come from vitest/config, not vite -- the vite one has no
// `test` key in its type, so `npx tsc --noEmit` rejects this file.
import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api':  { target: 'http://localhost:8000', changeOrigin: true,
                 rewrite: (p) => p.replace(/^\/api/, '') },
      '/live': { target: 'ws://localhost:8000', ws: true },
    },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/setupTests.ts'],
  },
})
```

- [ ] **Step 6: Write `frontend/src/setupTests.ts`**

```ts
import '@testing-library/jest-dom/vitest'
```

- [ ] **Step 7: Add the test script to `package.json`**

Add to the `"scripts"` object:

```json
"test": "vitest run",
"test:watch": "vitest"
```

- [ ] **Step 8: Write the failing test `frontend/src/lib/theme.test.ts`**

```ts
import { describe, it, expect } from 'vitest'
import { severityColor, causeLabel, SEVERITY_ORDER } from './theme'

describe('severityColor', () => {
  it('maps every band to a distinct dot colour', () => {
    const dots = SEVERITY_ORDER.map((s) => severityColor(s).dot)
    expect(new Set(dots).size).toBe(4)
  })

  it('uses muted green for Normal and muted red for Critical', () => {
    expect(severityColor('Normal').dot).toContain('healthy')
    expect(severityColor('Critical').dot).toContain('danger-700')
  })

  it('falls back to Normal styling for an unknown band', () => {
    expect(severityColor('Nonsense' as never)).toEqual(severityColor('Normal'))
  })
})

describe('causeLabel', () => {
  it('title-cases the shouty backend verdicts', () => {
    expect(causeLabel('SENSOR MALFUNCTION')).toBe('Sensor malfunction')
    expect(causeLabel('POTENTIAL GENUINE METEOROLOGICAL EVENT'))
      .toBe('Potential genuine meteorological event')
  })

  it('keeps the dash-separated verdicts readable', () => {
    expect(causeLabel('UNCERTAIN - OPERATOR REVIEW')).toBe('Uncertain - operator review')
  })
})
```

- [ ] **Step 9: Run the test to verify it fails**

Run: `cd frontend && npm test`
Expected: FAIL — `Failed to resolve import "./theme"`

- [ ] **Step 10: Write `frontend/src/lib/theme.ts`**

```ts
export type Severity = 'Normal' | 'Suspicious' | 'High' | 'Critical'

export const SEVERITY_ORDER: Severity[] = ['Normal', 'Suspicious', 'High', 'Critical']

type Tone = { bg: string; text: string; dot: string }

const TONES: Record<Severity, Tone> = {
  Normal:     { bg: 'bg-healthy-700/10', text: 'text-healthy-700', dot: 'bg-healthy-700' },
  Suspicious: { bg: 'bg-amber-600/10',   text: 'text-amber-700',   dot: 'bg-amber-600' },
  High:       { bg: 'bg-danger-600/10',  text: 'text-danger-600',  dot: 'bg-danger-600' },
  Critical:   { bg: 'bg-danger-700/10',  text: 'text-danger-700',  dot: 'bg-danger-700' },
}

export function severityColor(s: Severity): Tone {
  return TONES[s] ?? TONES.Normal
}

/** Backend verdicts are SHOUTED. Render them as sentence case. */
export function causeLabel(cause: string): string {
  if (!cause) return ''
  const lower = cause.toLowerCase()
  return lower.charAt(0).toUpperCase() + lower.slice(1)
}
```

- [ ] **Step 11: Run the test to verify it passes**

Run: `cd frontend && npm test`
Expected: PASS — 5 tests

- [ ] **Step 12: Write `frontend/src/App.tsx` (shell with the three routes)**

```tsx
import { NavLink, Outlet } from 'react-router-dom'

const tabs = [
  { to: '/',          label: 'Dashboard', end: true },
  { to: '/simulator', label: 'Simulator', end: false },
  { to: '/reports',   label: 'Reports',   end: false },
]

export default function App() {
  return (
    <div className="flex h-full flex-col">
      <header className="flex items-center gap-6 border-b border-navy-600 bg-navy-800 px-5 py-3">
        <div>
          <h1 className="text-sm font-semibold tracking-wide text-slate-50">SKYGUARD AI</h1>
          <p className="text-[11px] text-slate-400">
            Automatic Weather Station integrity monitoring
          </p>
        </div>
        <nav className="flex gap-1">
          {tabs.map((t) => (
            <NavLink
              key={t.to}
              to={t.to}
              end={t.end}
              className={({ isActive }) =>
                `rounded px-3 py-1.5 text-xs font-medium transition-colors ${
                  isActive
                    ? 'bg-teal-700 text-slate-50'
                    : 'text-slate-400 hover:bg-navy-700 hover:text-slate-200'
                }`
              }
            >
              {t.label}
            </NavLink>
          ))}
        </nav>
      </header>
      <main className="min-h-0 flex-1 overflow-auto">
        <Outlet />
      </main>
    </div>
  )
}
```

- [ ] **Step 13: Write `frontend/src/main.tsx`**

Create placeholder page files first so the router resolves — each is replaced in a later task.

```bash
mkdir -p src/pages src/components
printf 'export default function Dashboard() { return <div>Dashboard</div> }\n' > src/pages/Dashboard.tsx
printf 'export default function Simulator() { return <div>Simulator</div> }\n' > src/pages/Simulator.tsx
printf 'export default function Reports() { return <div>Reports</div> }\n' > src/pages/Reports.tsx
```

```tsx
import React from 'react'
import ReactDOM from 'react-dom/client'
import { createBrowserRouter, RouterProvider } from 'react-router-dom'
import App from './App'
import Dashboard from './pages/Dashboard'
import Simulator from './pages/Simulator'
import Reports from './pages/Reports'
import './index.css'

const router = createBrowserRouter([
  {
    path: '/',
    element: <App />,
    children: [
      { index: true, element: <Dashboard /> },
      { path: 'simulator', element: <Simulator /> },
      { path: 'reports', element: <Reports /> },
    ],
  },
])

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <RouterProvider router={router} />
  </React.StrictMode>,
)
```

- [ ] **Step 14: Verify the shell renders**

Run: `cd frontend && npm run dev`
Open http://localhost:5173 — expect the navy header, three working tabs, no console errors.

- [ ] **Step 15: Commit**

```bash
cd C:/Users/akshi/OneDrive/Desktop/Skyguard
git add frontend
git commit -m "feat(frontend): scaffold Vite app with spec palette and test harness"
```

---

### Task 2: API types, REST client, live WebSocket store

**Files:**
- Create: `frontend/src/lib/types.ts`, `frontend/src/lib/api.ts`, `frontend/src/lib/useLive.ts`
- Test: `frontend/src/lib/useLive.test.ts`

**Interfaces:**
- Consumes: `Severity` from `lib/theme`
- Produces:
  - `type StationLive`, `type AlertRow`, `type StationRow`, `type ReadingRow`, `type Fault`, `type LiveState`
  - `liveReducer(state: LiveState, msg: WsMessage): LiveState`
  - `initialLiveState: LiveState`
  - `useLive(): LiveState & { connected: boolean }`
  - `api.stations()`, `api.readings(id, limit)`, `api.alerts(filters)`, `api.acknowledge(id)`, `api.overrideOptions(id)`, `api.override(id, reason)`, `api.inject(body)`, `api.resetSim()`, `api.faults()`, `api.exportUrl(filters)`

- [ ] **Step 1: Write `frontend/src/lib/types.ts`**

Field names copied verbatim from live backend payloads — do not rename.

```ts
import type { Severity } from './theme'

export type Params = 'temp' | 'humidity' | 'pressure' | 'wind_speed' | 'wind_dir' | 'rainfall'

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
  confidence: number
  likely_cause: string
  parameter: Params
  temporal_score: number
  spatial_score: number
  cross_sensor_score: number
  evidence: string[]
  reading: Partial<Record<Params, number | null>>
}

/** GET /stations — adds persisted fields the socket does not carry. */
export interface StationRow {
  station_id: string
  name: string
  lat: number
  lng: number
  cluster_id: string | null
  health_score: number
  data_quality: number
  neighbors: string[]
  severity: Severity
  final_score: number
  likely_cause: string
  latest: Partial<Record<Params, number | null>>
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
  status: 'open' | 'acknowledged' | 'overridden'
  training_signal: string | null
  priority?: number
  is_sensor_fault?: boolean
}

export interface ReadingRow {
  reading_id: number
  timestamp: string
  temp: number | null
  humidity: number | null
  pressure: number | null
  wind_speed: number | null
  wind_dir: number | null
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
  | { type: 'snapshot'; stations: StationLive[]; faults: Fault[] }
  | { type: 'tick'; tick: number; timestamp: string | null
      stations: StationLive[]; alerts: AlertRow[]; faults: Fault[] }

export interface LiveState {
  tick: number
  timestamp: string | null
  stations: StationLive[]
  alerts: AlertRow[]
  faults: Fault[]
}
```

- [ ] **Step 2: Write the failing test `frontend/src/lib/useLive.test.ts`**

```ts
import { describe, it, expect } from 'vitest'
import { liveReducer, initialLiveState } from './useLive'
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
```

- [ ] **Step 3: Run the test to verify it fails**

Run: `cd frontend && npm test`
Expected: FAIL — `Failed to resolve import "./useLive"`

- [ ] **Step 4: Write `frontend/src/lib/useLive.ts`**

```ts
import { useEffect, useReducer, useRef, useState } from 'react'
import type { AlertRow, LiveState, WsMessage } from './types'

const MAX_ALERTS = 200

export const initialLiveState: LiveState = {
  tick: 0, timestamp: null, stations: [], alerts: [], faults: [],
}

function mergeAlerts(existing: AlertRow[], incoming: AlertRow[]): AlertRow[] {
  if (incoming.length === 0) return existing
  // The backend escalates an open alert in place rather than opening a new row,
  // so an incoming id we already hold is an update, not a duplicate.
  const byId = new Map(existing.map((a) => [a.alert_id, a]))
  for (const a of incoming) byId.set(a.alert_id, a)
  return [...byId.values()]
    .sort((a, b) => b.alert_id - a.alert_id)
    .slice(0, MAX_ALERTS)
}

export function liveReducer(state: LiveState, msg: WsMessage): LiveState {
  switch (msg.type) {
    case 'snapshot':
      return { ...state, stations: msg.stations, faults: msg.faults }
    case 'tick':
      return {
        tick: msg.tick,
        timestamp: msg.timestamp,
        stations: msg.stations,
        alerts: mergeAlerts(state.alerts, msg.alerts),
        faults: msg.faults,
      }
    default:
      return state
  }
}

export function useLive() {
  const [state, dispatch] = useReducer(liveReducer, initialLiveState)
  const [connected, setConnected] = useState(false)
  const wsRef = useRef<WebSocket | null>(null)

  useEffect(() => {
    let closed = false
    let retry: ReturnType<typeof setTimeout>
    let keepalive: ReturnType<typeof setInterval>

    const connect = () => {
      const proto = location.protocol === 'https:' ? 'wss' : 'ws'
      const ws = new WebSocket(`${proto}://${location.host}/live`)
      wsRef.current = ws

      ws.onopen = () => {
        setConnected(true)
        // The server blocks on receive_text(); without traffic it cannot
        // detect a dead client promptly.
        keepalive = setInterval(() => {
          if (ws.readyState === WebSocket.OPEN) ws.send('ping')
        }, 25_000)
      }
      ws.onmessage = (e) => {
        try { dispatch(JSON.parse(e.data) as WsMessage) } catch { /* ignore junk */ }
      }
      ws.onclose = () => {
        setConnected(false)
        clearInterval(keepalive)
        // Backend restarts constantly under --reload; reconnect quietly.
        if (!closed) retry = setTimeout(connect, 2000)
      }
      ws.onerror = () => ws.close()
    }

    connect()
    return () => {
      closed = true
      clearTimeout(retry)
      clearInterval(keepalive)
      wsRef.current?.close()
    }
  }, [])

  return { ...state, connected }
}
```

- [ ] **Step 5: Run the test to verify it passes**

Run: `cd frontend && npm test`
Expected: PASS — 5 new tests (10 total)

- [ ] **Step 6: Write `frontend/src/lib/api.ts`**

```ts
import type { AlertRow, Fault, ReadingRow, StationRow } from './types'

const BASE = '/api'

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
```

- [ ] **Step 7: Verify the client reaches the running backend**

With uvicorn running and `npm run dev` up, open the browser console at http://localhost:5173 and run:

```js
await (await fetch('/api/health')).json()
```

Expected: `{status: 'ok', scoring_enabled: true, source: 'ReplaySource', ticks: <n>, ...}`

- [ ] **Step 8: Commit**

```bash
git add frontend/src/lib
git commit -m "feat(frontend): add API types, REST client and live WebSocket store"
```

---

### Task 3: Alert prioritisation and severity components

**Files:**
- Create: `frontend/src/lib/priority.ts`, `frontend/src/components/SeverityBadge.tsx`, `frontend/src/components/HealthBadge.tsx`, `frontend/src/components/KpiCards.tsx`
- Test: `frontend/src/lib/priority.test.ts`

**Interfaces:**
- Consumes: `AlertRow`, `StationLive` from `lib/types`; `severityColor`, `Severity` from `lib/theme`
- Produces:
  - `SEVERITY_WEIGHT: Record<Severity, number>`
  - `alertPriority(a: AlertRow): number`
  - `sortByPriority(list: AlertRow[]): AlertRow[]`
  - `<SeverityBadge severity={Severity} />`
  - `<HealthBadge score={number} />`
  - `<KpiCards stations={StationLive[]} alerts={AlertRow[]} tick={number} connected={boolean} />`

- [ ] **Step 1: Write the failing test `frontend/src/lib/priority.test.ts`**

```ts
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
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `cd frontend && npm test`
Expected: FAIL — `Failed to resolve import "./priority"`

- [ ] **Step 3: Write `frontend/src/lib/priority.ts`**

```ts
import type { Severity } from './theme'
import type { AlertRow } from './types'

export const SEVERITY_WEIGHT: Record<Severity, number> = {
  Critical: 4, High: 3, Suspicious: 2, Normal: 1,
}

/** USP 9: confidence x severity_weight, never raw recency. */
export function alertPriority(a: AlertRow): number {
  return (a.confidence ?? 0) * (SEVERITY_WEIGHT[a.severity] ?? 1)
}

export function sortByPriority(list: AlertRow[]): AlertRow[] {
  return [...list].sort((x, y) => {
    // A resolved Critical must never bury a live High.
    const openDiff = Number(y.status === 'open') - Number(x.status === 'open')
    if (openDiff !== 0) return openDiff
    return alertPriority(y) - alertPriority(x)
  })
}
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `cd frontend && npm test`
Expected: PASS — 7 new tests (17 total)

- [ ] **Step 5: Write `frontend/src/components/SeverityBadge.tsx`**

```tsx
import { severityColor, type Severity } from '../lib/theme'

export default function SeverityBadge({ severity, className = '' }:
  { severity: Severity; className?: string }) {
  const t = severityColor(severity)
  return (
    <span className={`inline-flex items-center gap-1.5 rounded border border-current/20
                      px-2 py-0.5 text-[11px] font-medium ${t.bg} ${t.text} ${className}`}>
      <span className={`h-1.5 w-1.5 rounded-full ${t.dot}`} />
      {severity}
    </span>
  )
}
```

- [ ] **Step 6: Write `frontend/src/components/HealthBadge.tsx`**

```tsx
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
```

- [ ] **Step 7: Write `frontend/src/components/KpiCards.tsx`**

```tsx
import type { AlertRow, StationLive } from '../lib/types'

/** Steady state on clean data is ~91% Normal. Before the 24-reading rolling
 *  window fills, everything reads Suspicious -- say so instead of showing a
 *  wall of amber the operator cannot act on. */
const WARMUP_TICKS = 30

function Card({ label, value, hint }:
  { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded border border-slate-200 bg-white px-4 py-3">
      <div className="text-[11px] uppercase tracking-wide text-slate-500">{label}</div>
      <div className="mt-1 text-2xl font-semibold tabular-nums text-navy-800">{value}</div>
      {hint && <div className="mt-0.5 text-[11px] text-slate-500">{hint}</div>}
    </div>
  )
}

export default function KpiCards({ stations, alerts, tick, connected }: {
  stations: StationLive[]; alerts: AlertRow[]; tick: number; connected: boolean
}) {
  const warming = tick > 0 && tick < WARMUP_TICKS
  const open = alerts.filter((a) => a.status === 'open')
  const critical = open.filter((a) => a.severity === 'Critical' || a.severity === 'High')
  const faults = open.filter((a) => a.is_sensor_fault !== false &&
    a.likely_cause !== 'POTENTIAL GENUINE METEOROLOGICAL EVENT').length
  const events = open.length - faults

  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      <Card label="Stations reporting"
            value={`${stations.length} / 8`}
            hint={connected ? `tick ${tick}` : 'disconnected'} />
      <Card label="Open alerts" value={String(open.length)}
            hint={warming ? 'warming up - baseline still filling' : `${critical.length} high or critical`} />
      <Card label="Suspected sensor faults" value={String(faults)}
            hint="dispatch-worthy" />
      <Card label="Weather events" value={String(events)}
            hint="no maintenance needed" />
    </div>
  )
}
```

- [ ] **Step 8: Commit**

```bash
git add frontend/src
git commit -m "feat(frontend): add confidence-aware alert ordering and severity components"
```

---

### Task 4: Station map

**Files:**
- Create: `frontend/src/components/StationMap.tsx`
- Modify: `frontend/src/pages/Dashboard.tsx` (temporary harness to view it)

**Interfaces:**
- Consumes: `StationLive`, `StationRow` from `lib/types`; `severityColor` from `lib/theme`
- Produces: `<StationMap stations={StationLive[]} health={Record<string, number>} selected={string | null} onSelect={(id: string) => void} />`

- [ ] **Step 1: Write `frontend/src/components/StationMap.tsx`**

Leaflet's default marker icons 404 under Vite, so severity-coloured `CircleMarker`s are used instead — which is also what the spec asks for (colour-coded stations).

```tsx
import { MapContainer, TileLayer, CircleMarker, Tooltip, Polyline } from 'react-leaflet'
import { severityColor } from '../lib/theme'
import type { StationLive } from '../lib/types'

const HEX: Record<string, string> = {
  Normal: '#15803d', Suspicious: '#d97706', High: '#c2410c', Critical: '#b91c1c',
}

// Cluster membership is fixed by the spec; drawing it makes the spatial
// argument legible -- a judge can see which stations vouch for each other.
const CLUSTER_LINKS: [string, string][] = [
  ['DEL', 'JAI'], ['DEL', 'CHD'], ['JAI', 'CHD'], ['BOM', 'PNQ'],
]

export default function StationMap({ stations, health, selected, onSelect }: {
  stations: StationLive[]
  health: Record<string, number>
  selected: string | null
  onSelect: (id: string) => void
}) {
  const byId = Object.fromEntries(stations.map((s) => [s.station_id, s]))

  return (
    <MapContainer
      center={[22.5, 79]} zoom={5} minZoom={4} maxZoom={8}
      className="h-full w-full rounded border border-slate-200"
      scrollWheelZoom
    >
      <TileLayer
        attribution='&copy; OpenStreetMap contributors &copy; CARTO'
        url="https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png"
      />

      {CLUSTER_LINKS.map(([a, b]) =>
        byId[a] && byId[b] ? (
          <Polyline key={`${a}-${b}`}
            positions={[[byId[a].lat, byId[a].lng], [byId[b].lat, byId[b].lng]]}
            pathOptions={{ color: '#94a3b8', weight: 1, dashArray: '3 4' }} />
        ) : null,
      )}

      {stations.map((s) => {
        const isSel = s.station_id === selected
        return (
          <CircleMarker
            key={s.station_id}
            center={[s.lat, s.lng]}
            radius={isSel ? 12 : 8}
            pathOptions={{
              color: isSel ? '#0e7490' : '#ffffff',
              weight: isSel ? 3 : 1.5,
              fillColor: HEX[s.severity] ?? HEX.Normal,
              fillOpacity: 0.9,
            }}
            eventHandlers={{ click: () => onSelect(s.station_id) }}
          >
            <Tooltip direction="top" offset={[0, -6]}>
              <div className="text-xs">
                <div className="font-semibold">{s.name}</div>
                <div>{s.severity} &middot; score {s.final_score.toFixed(2)}</div>
                <div className="text-slate-500">
                  health {(health[s.station_id] ?? 100).toFixed(0)}
                </div>
              </div>
            </Tooltip>
          </CircleMarker>
        )
      })}
    </MapContainer>
  )
}
```

- [ ] **Step 2: Wire a temporary harness into `frontend/src/pages/Dashboard.tsx`**

```tsx
import { useState } from 'react'
import StationMap from '../components/StationMap'
import { useLive } from '../lib/useLive'

export default function Dashboard() {
  const live = useLive()
  const [selected, setSelected] = useState<string | null>(null)
  return (
    <div className="h-[70vh] p-4">
      <StationMap stations={live.stations} health={{}}
                  selected={selected} onSelect={setSelected} />
    </div>
  )
}
```

- [ ] **Step 3: Verify the map renders with live data**

With uvicorn running, open http://localhost:5173.
Expected: India basemap, 8 circles, dashed lines linking Delhi/Jaipur/Chandigarh and Mumbai/Pune, tooltips on hover, click turns a marker teal-ringed. Bhopal, Kolkata and Chennai must have **no** connecting lines.

- [ ] **Step 4: Commit**

```bash
git add frontend/src
git commit -m "feat(frontend): add Leaflet station map with cluster links"
```

---

### Task 5: Live alert panel and severity-differentiated sound

**Files:**
- Create: `frontend/src/components/AlertPanel.tsx`, `frontend/src/lib/useAlertSound.ts`
- Test: `frontend/src/components/AlertPanel.test.tsx`

**Interfaces:**
- Consumes: `sortByPriority` from `lib/priority`; `AlertRow` from `lib/types`; `SeverityBadge`
- Produces: `<AlertPanel alerts={AlertRow[]} selected={string | null} onSelect={(stationId: string) => void} />`, `useAlertSound(alerts: AlertRow[], enabled: boolean): void`

- [ ] **Step 1: Write the failing test `frontend/src/components/AlertPanel.test.tsx`**

```tsx
import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import AlertPanel from './AlertPanel'
import type { AlertRow } from '../lib/types'

const a = (over: Partial<AlertRow>): AlertRow => ({
  alert_id: 1, station_id: 'DEL', station_name: 'Delhi',
  timestamp: '2024-01-01T00:00:00', severity: 'Suspicious', alert_type: 'Spike',
  parameter: 'temp', observed_value: 30, expected_range: '20-24C', change: '+8C',
  anomaly_score: 0.5, likely_cause: 'SENSOR MALFUNCTION', confidence: 60,
  evidence: [], recommended_action: null, acknowledged: false,
  status: 'open', training_signal: null, ...over,
})

describe('AlertPanel', () => {
  it('renders an empty state rather than a blank box', () => {
    render(<AlertPanel alerts={[]} selected={null} onSelect={() => {}} />)
    expect(screen.getByText(/no open alerts/i)).toBeInTheDocument()
  })

  it('orders by priority, not by recency', () => {
    const alerts = [
      a({ alert_id: 1, station_name: 'Delhi', severity: 'Suspicious', confidence: 95 }),
      a({ alert_id: 2, station_name: 'Kolkata', severity: 'Critical', confidence: 57 }),
    ]
    render(<AlertPanel alerts={alerts} selected={null} onSelect={() => {}} />)
    const rows = screen.getAllByRole('button')
    expect(rows[0]).toHaveTextContent('Kolkata')
  })

  it('calls onSelect with the station id when a row is clicked', async () => {
    const onSelect = vi.fn()
    render(<AlertPanel alerts={[a({ station_id: 'CCU' })]}
                       selected={null} onSelect={onSelect} />)
    await userEvent.click(screen.getAllByRole('button')[0])
    expect(onSelect).toHaveBeenCalledWith('CCU')
  })

  it('shows the anomaly shape so the operator can tell a drift from a spike', () => {
    render(<AlertPanel alerts={[a({ alert_type: 'Drift' })]}
                       selected={null} onSelect={() => {}} />)
    expect(screen.getByText('Drift')).toBeInTheDocument()
  })
})
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `cd frontend && npm test`
Expected: FAIL — `Failed to resolve import "./AlertPanel"`

- [ ] **Step 3: Write `frontend/src/components/AlertPanel.tsx`**

```tsx
import { sortByPriority } from '../lib/priority'
import { causeLabel } from '../lib/theme'
import type { AlertRow } from '../lib/types'
import SeverityBadge from './SeverityBadge'

export default function AlertPanel({ alerts, selected, onSelect }: {
  alerts: AlertRow[]
  selected: string | null
  onSelect: (stationId: string) => void
}) {
  const open = sortByPriority(alerts.filter((a) => a.status === 'open'))

  return (
    <div className="flex h-full flex-col rounded border border-slate-200 bg-white">
      <div className="flex items-baseline justify-between border-b border-slate-200 px-3 py-2">
        <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
          Live alerts
        </h2>
        <span className="text-[11px] text-slate-500">
          ordered by confidence &times; severity
        </span>
      </div>

      {open.length === 0 ? (
        <p className="px-3 py-6 text-center text-xs text-slate-500">
          No open alerts. All 8 stations reporting normally.
        </p>
      ) : (
        <ul className="min-h-0 flex-1 divide-y divide-slate-200 overflow-auto">
          {open.map((a) => (
            <li key={a.alert_id}>
              <button
                onClick={() => onSelect(a.station_id)}
                className={`w-full px-3 py-2 text-left transition-colors hover:bg-slate-50
                  ${selected === a.station_id ? 'bg-teal-700/5' : ''}`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-medium text-navy-800">
                    {a.station_name ?? a.station_id}
                  </span>
                  <SeverityBadge severity={a.severity} />
                </div>
                <div className="mt-0.5 text-xs text-slate-500">
                  {causeLabel(a.likely_cause)}
                </div>
                <div className="mt-1 flex items-center gap-2 text-[11px] text-slate-500">
                  <span className="rounded bg-slate-200 px-1.5 py-0.5 font-medium
                                   text-navy-700">
                    {a.alert_type}
                  </span>
                  <span className="tabular-nums">
                    {a.parameter} {a.observed_value ?? '--'}
                  </span>
                  {a.change && <span className="tabular-nums">{a.change}</span>}
                  <span className="ml-auto tabular-nums">
                    score {a.anomaly_score.toFixed(2)}
                  </span>
                </div>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `cd frontend && npm test`
Expected: PASS — 4 new tests (21 total)

- [ ] **Step 5: Write `frontend/src/lib/useAlertSound.ts`**

Demo-only, per the spec. WebAudio avoids shipping audio files, and browsers block audio before a user gesture — the Dashboard toggle supplies that gesture.

```ts
import { useEffect, useRef } from 'react'
import type { AlertRow } from './types'

// Distinct pitch per band so an operator can identify severity without looking.
const TONE: Record<string, { freq: number; ms: number; times: number }> = {
  Critical:   { freq: 320, ms: 180, times: 3 },
  High:       { freq: 440, ms: 160, times: 2 },
  Suspicious: { freq: 560, ms: 120, times: 1 },
}

function beep(ctx: AudioContext, freq: number, ms: number, delay: number) {
  const osc = ctx.createOscillator()
  const gain = ctx.createGain()
  osc.type = 'sine'
  osc.frequency.value = freq
  // Ramp rather than switch, or the speaker clicks.
  gain.gain.setValueAtTime(0.0001, ctx.currentTime + delay)
  gain.gain.exponentialRampToValueAtTime(0.15, ctx.currentTime + delay + 0.01)
  gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + delay + ms / 1000)
  osc.connect(gain).connect(ctx.destination)
  osc.start(ctx.currentTime + delay)
  osc.stop(ctx.currentTime + delay + ms / 1000 + 0.02)
}

export function useAlertSound(alerts: AlertRow[], enabled: boolean): void {
  const seen = useRef<Set<number>>(new Set())
  const ctxRef = useRef<AudioContext | null>(null)
  const primed = useRef(false)

  useEffect(() => {
    // Record everything already on screen so enabling the toggle does not
    // replay the backlog.
    if (!primed.current) {
      alerts.forEach((a) => seen.current.add(a.alert_id))
      primed.current = true
      return
    }
    if (!enabled) {
      alerts.forEach((a) => seen.current.add(a.alert_id))
      return
    }

    const fresh = alerts.filter(
      (a) => !seen.current.has(a.alert_id) && a.status === 'open' && TONE[a.severity])
    fresh.forEach((a) => seen.current.add(a.alert_id))
    if (fresh.length === 0) return

    // Only sound the worst new alert; a burst of beeps is noise, not signal.
    const worst = fresh.reduce((w, a) =>
      (TONE[a.severity]!.freq < TONE[w.severity]!.freq ? a : w))
    const tone = TONE[worst.severity]!

    ctxRef.current ??= new AudioContext()
    const ctx = ctxRef.current
    if (ctx.state === 'suspended') void ctx.resume()
    for (let i = 0; i < tone.times; i++) {
      beep(ctx, tone.freq, tone.ms, i * ((tone.ms + 90) / 1000))
    }
  }, [alerts, enabled])
}
```

- [ ] **Step 6: Commit**

```bash
git add frontend/src
git commit -m "feat(frontend): add live alert panel and severity-differentiated sound"
```

---

### Task 6: Trend chart, SkyGuard Explains, station detail

**Files:**
- Create: `frontend/src/components/TrendChart.tsx`, `frontend/src/components/ExplainsPanel.tsx`, `frontend/src/components/StationDetail.tsx`
- Test: `frontend/src/components/ExplainsPanel.test.tsx`

**Interfaces:**
- Consumes: `api.readings` from `lib/api`; `StationLive`, `ReadingRow` from `lib/types`; `causeLabel` from `lib/theme`
- Produces: `<TrendChart readings={ReadingRow[]} parameter={Params} />`, `<ExplainsPanel station={StationLive} />`, `<StationDetail station={StationLive | null} />`

- [ ] **Step 1: Write the failing test `frontend/src/components/ExplainsPanel.test.tsx`**

```tsx
import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import ExplainsPanel from './ExplainsPanel'
import type { StationLive } from '../lib/types'

const s = (over: Partial<StationLive> = {}): StationLive => ({
  station_id: 'CCU', name: 'Kolkata', lat: 22.5, lng: 88.3,
  severity: 'Critical', final_score: 0.92, confidence: 57.5,
  likely_cause: 'SENSOR MALFUNCTION', parameter: 'temp',
  temporal_score: 1.0, spatial_score: 0.5, cross_sensor_score: 1.0,
  evidence: ['temporal deviation scores 1.00', 'no cluster neighbours'],
  reading: { temp: 42.1 }, ...over,
})

describe('ExplainsPanel', () => {
  it('shows all three channel scores, since the verdict rests on their pattern', () => {
    render(<ExplainsPanel station={s()} />)
    expect(screen.getByText(/temporal/i)).toBeInTheDocument()
    expect(screen.getByText(/spatial/i)).toBeInTheDocument()
    expect(screen.getByText(/cross-sensor/i)).toBeInTheDocument()
  })

  it('renders the verdict in readable case', () => {
    render(<ExplainsPanel station={s()} />)
    expect(screen.getByText('Sensor malfunction')).toBeInTheDocument()
  })

  it('lists every evidence line the backend supplied', () => {
    render(<ExplainsPanel station={s()} />)
    expect(screen.getByText(/no cluster neighbours/)).toBeInTheDocument()
  })

  it('labels confidence as boundary distance, not certainty', () => {
    // Guards against the misreading that a 57.5% Critical is "unreliable".
    render(<ExplainsPanel station={s()} />)
    expect(screen.getByText(/boundary confidence/i)).toBeInTheDocument()
  })

  it('flags that spatial is neutral for an isolated station', () => {
    render(<ExplainsPanel station={s({ spatial_score: 0.5 })} />)
    expect(screen.getByText(/no neighbours/i)).toBeInTheDocument()
  })
})
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `cd frontend && npm test`
Expected: FAIL — `Failed to resolve import "./ExplainsPanel"`

- [ ] **Step 3: Write `frontend/src/components/ExplainsPanel.tsx`**

```tsx
import { causeLabel } from '../lib/theme'
import type { StationLive } from '../lib/types'

const ISOLATED = new Set(['BHO', 'CCU', 'MAA'])

function Bar({ label, value, note }:
  { label: string; value: number; note?: string }) {
  return (
    <div>
      <div className="flex items-baseline justify-between text-[11px]">
        <span className="text-slate-500">{label}</span>
        <span className="tabular-nums font-medium text-navy-800">{value.toFixed(2)}</span>
      </div>
      <div className="mt-1 h-1.5 rounded bg-slate-200">
        <div className="h-1.5 rounded bg-teal-700"
             style={{ width: `${Math.min(100, value * 100)}%` }} />
      </div>
      {note && <p className="mt-0.5 text-[10px] text-slate-500">{note}</p>}
    </div>
  )
}

export default function ExplainsPanel({ station }: { station: StationLive }) {
  const isolated = ISOLATED.has(station.station_id)
  return (
    <section className="rounded border border-slate-200 bg-white p-3">
      <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
        SkyGuard Explains
      </h3>

      <p className="mt-2 text-sm font-medium text-navy-800">
        {causeLabel(station.likely_cause)}
      </p>
      <p className="text-[11px] text-slate-500">
        score {station.final_score.toFixed(2)} &middot;{' '}
        {station.confidence.toFixed(0)}% boundary confidence
      </p>

      <div className="mt-3 space-y-2.5">
        <Bar label="Temporal (own history)" value={station.temporal_score} />
        <Bar label="Spatial (vs neighbours)" value={station.spatial_score}
             note={isolated ? 'No neighbours - held neutral at 0.50' : undefined} />
        <Bar label="Cross-sensor (physical consistency)"
             value={station.cross_sensor_score} />
      </div>

      {station.evidence.length > 0 && (
        <>
          <h4 className="mt-4 text-[11px] font-semibold uppercase tracking-wide
                         text-slate-500">
            Evidence
          </h4>
          <ul className="mt-1 space-y-1">
            {station.evidence.map((e, i) => (
              <li key={i} className="flex gap-1.5 text-[11px] leading-snug text-navy-700">
                <span className="text-slate-400">&bull;</span>
                <span>{e}</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  )
}
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `cd frontend && npm test`
Expected: PASS — 5 new tests (26 total)

- [ ] **Step 5: Write `frontend/src/components/TrendChart.tsx`**

```tsx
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
```

- [ ] **Step 6: Write `frontend/src/components/StationDetail.tsx`**

This is the spec's "Historical Trend/Pattern panel" (USP 8) plus the trend chart plus SkyGuard Explains, composed in one column.

```tsx
import { useEffect, useState } from 'react'
import { api } from '../lib/api'
import type { Params, ReadingRow, StationLive } from '../lib/types'
import ExplainsPanel from './ExplainsPanel'
import TrendChart from './TrendChart'

const PARAMS: Params[] = ['temp', 'humidity', 'pressure', 'wind_speed']

export default function StationDetail({ station }: { station: StationLive | null }) {
  const [readings, setReadings] = useState<ReadingRow[]>([])
  const [param, setParam] = useState<Params>('temp')

  useEffect(() => {
    if (!station) return
    let live = true
    api.readings(station.station_id, 200)
      .then((r) => { if (live) setReadings(r) })
      .catch(() => { if (live) setReadings([]) })
    return () => { live = false }
    // Re-fetch as the tick advances so the chart tracks the live feed.
  }, [station?.station_id, station?.final_score])

  if (!station) {
    return (
      <div className="rounded border border-slate-200 bg-white p-6 text-center
                      text-xs text-slate-500">
        Select a station on the map or an alert to inspect it.
      </div>
    )
  }

  const vals = readings.map((r) => r[param]).filter((v): v is number => v != null)
  const min = vals.length ? Math.min(...vals) : null
  const max = vals.length ? Math.max(...vals) : null
  const mean = vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : null

  return (
    <div className="space-y-3">
      <section className="rounded border border-slate-200 bg-white p-3">
        <div className="flex items-baseline justify-between">
          <h3 className="text-sm font-semibold text-navy-800">{station.name}</h3>
          <span className="text-[11px] text-slate-500">{station.station_id}</span>
        </div>

        <div className="mt-2 flex flex-wrap gap-1">
          {PARAMS.map((p) => (
            <button key={p} onClick={() => setParam(p)}
              className={`rounded px-2 py-1 text-[11px] font-medium transition-colors
                ${param === p ? 'bg-teal-700 text-slate-50'
                              : 'bg-slate-200 text-navy-700 hover:bg-slate-300'}`}>
              {p}
            </button>
          ))}
        </div>

        <TrendChart readings={readings} parameter={param} />

        <div className="mt-2 grid grid-cols-3 gap-2 border-t border-slate-200 pt-2">
          {[['min', min], ['mean', mean], ['max', max]].map(([label, v]) => (
            <div key={label as string}>
              <div className="text-[10px] uppercase tracking-wide text-slate-500">
                {label as string}
              </div>
              <div className="text-sm tabular-nums text-navy-800">
                {v == null ? '--' : (v as number).toFixed(1)}
              </div>
            </div>
          ))}
        </div>
        <p className="mt-1 text-[10px] text-slate-500">
          Historical trend over the last {readings.length} readings.
        </p>
      </section>

      <ExplainsPanel station={station} />
    </div>
  )
}
```

- [ ] **Step 7: Commit**

```bash
git add frontend/src
git commit -m "feat(frontend): add trend chart, SkyGuard Explains and station detail"
```

---

### Task 7: Dashboard page assembly

**Files:**
- Modify: `frontend/src/pages/Dashboard.tsx` (replace the Task 4 harness)

**Interfaces:**
- Consumes: `useLive`, `api.stations`, `KpiCards`, `StationMap`, `AlertPanel`, `StationDetail`, `useAlertSound`
- Produces: the finished Dashboard route

- [ ] **Step 1: Write `frontend/src/pages/Dashboard.tsx`**

```tsx
import { useEffect, useMemo, useState } from 'react'
import AlertPanel from '../components/AlertPanel'
import KpiCards from '../components/KpiCards'
import StationDetail from '../components/StationDetail'
import StationMap from '../components/StationMap'
import HealthBadge from '../components/HealthBadge'
import { api } from '../lib/api'
import { useAlertSound } from '../lib/useAlertSound'
import { useLive } from '../lib/useLive'
import type { StationRow } from '../lib/types'

export default function Dashboard() {
  const live = useLive()
  const [selected, setSelected] = useState<string | null>(null)
  const [rows, setRows] = useState<StationRow[]>([])
  const [sound, setSound] = useState(false)

  useAlertSound(live.alerts, sound)

  // health_score and data_quality are persisted, not carried on the socket.
  useEffect(() => {
    const pull = () => api.stations().then(setRows).catch(() => {})
    pull()
    const id = setInterval(pull, 10_000)
    return () => clearInterval(id)
  }, [])

  const health = useMemo(
    () => Object.fromEntries(rows.map((r) => [r.station_id, r.health_score])),
    [rows])

  const station = live.stations.find((s) => s.station_id === selected) ?? null
  const selectedRow = rows.find((r) => r.station_id === selected)

  return (
    <div className="space-y-3 p-4">
      <div className="flex items-center justify-between">
        <KpiCards stations={live.stations} alerts={live.alerts}
                  tick={live.tick} connected={live.connected} />
      </div>

      <div className="flex items-center gap-3">
        <span className={`inline-flex items-center gap-1.5 text-[11px]
          ${live.connected ? 'text-healthy-700' : 'text-danger-700'}`}>
          <span className={`h-1.5 w-1.5 rounded-full
            ${live.connected ? 'bg-healthy-700' : 'bg-danger-700'}`} />
          {live.connected ? 'Live' : 'Reconnecting'}
        </span>
        <label className="flex cursor-pointer items-center gap-1.5 text-[11px]
                          text-slate-500">
          <input type="checkbox" checked={sound}
                 onChange={(e) => setSound(e.target.checked)}
                 className="accent-teal-700" />
          Alert sound
        </label>
        {selectedRow && (
          <div className="ml-auto flex items-center gap-2 text-[11px] text-slate-500">
            <HealthBadge score={selectedRow.health_score} />
            <span>data quality {selectedRow.data_quality.toFixed(0)}%</span>
          </div>
        )}
      </div>

      <div className="grid gap-3 lg:grid-cols-[1fr_20rem_22rem]">
        <div className="h-[32rem]">
          <StationMap stations={live.stations} health={health}
                      selected={selected} onSelect={setSelected} />
        </div>
        <div className="h-[32rem]">
          <AlertPanel alerts={live.alerts} selected={selected}
                      onSelect={setSelected} />
        </div>
        <div className="h-[32rem] overflow-auto">
          <StationDetail station={station} />
        </div>
      </div>
    </div>
  )
}
```

- [ ] **Step 2: Verify the Dashboard end to end**

With uvicorn running and `npm run dev`:
1. Open http://localhost:5173 — KPI cards populate, map shows 8 stations, "Live" indicator green.
2. Click a map marker — the right column fills with a trend chart and SkyGuard Explains showing three score bars.
3. In another terminal, inject a fault:
   ```bash
   curl -X POST http://localhost:8000/simulator/inject -H "Content-Type: application/json" \
     -d "{\"kind\":\"spike\",\"station_id\":\"CCU\",\"param\":\"temp\"}"
   ```
4. Within ~4 seconds Kolkata's marker turns red and an alert appears at the top of the panel.
5. Reset: `curl -X POST http://localhost:8000/simulator/reset`

- [ ] **Step 3: Commit**

```bash
git add frontend/src
git commit -m "feat(frontend): assemble the Dashboard page"
```

---

### Task 8: Simulator page

**Files:**
- Modify: `frontend/src/pages/Simulator.tsx`

**Interfaces:**
- Consumes: `api.inject`, `api.faults`, `api.resetSim`, `api.clearFault`; `useLive`
- Produces: the finished Simulator route

- [ ] **Step 1: Write `frontend/src/pages/Simulator.tsx`**

```tsx
import { useEffect, useState } from 'react'
import { api, type SimulatorInfo } from '../lib/api'
import { useLive } from '../lib/useLive'

const STATIONS: [string, string][] = [
  ['DEL', 'Delhi'], ['JAI', 'Jaipur'], ['CHD', 'Chandigarh'],
  ['BOM', 'Mumbai'], ['PNQ', 'Pune'],
  ['BHO', 'Bhopal'], ['CCU', 'Kolkata'], ['MAA', 'Chennai'],
]
const ISOLATED = new Set(['BHO', 'CCU', 'MAA'])

const SENSOR_FAULTS: { kind: string; label: string; blurb: string }[] = [
  { kind: 'spike', label: 'Spike', blurb: 'One displaced reading' },
  { kind: 'drift', label: 'Drift', blurb: 'Slow ramp, invisible per reading' },
  { kind: 'stuck', label: 'Stuck', blurb: 'Sensor freezes on one value' },
  { kind: 'corruption', label: 'Corruption', blurb: 'Value outside physical range' },
  { kind: 'comm-failure', label: 'Comm failure', blurb: 'Station stops transmitting' },
]

export default function Simulator() {
  const live = useLive()
  const [station, setStation] = useState('CCU')
  const [param, setParam] = useState('temp')
  const [info, setInfo] = useState<SimulatorInfo | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)

  const refresh = () => api.faults().then(setInfo).catch(() => {})
  useEffect(() => { refresh() }, [live.tick])

  const run = async (fn: () => Promise<unknown>, note: string) => {
    setErr(null)
    try { await fn(); setMsg(note); refresh() }
    catch (e) { setErr(e instanceof Error ? e.message : String(e)) }
  }

  return (
    <div className="mx-auto max-w-4xl space-y-4 p-4">
      <div className="rounded border border-amber-600/30 bg-amber-600/5 px-3 py-2">
        <p className="text-xs text-amber-700">
          Demo controls. Faults are applied after the data source and before any
          detection stage &mdash; the detector cannot tell an injected reading from
          a real one.
        </p>
      </div>

      <section className="rounded border border-slate-200 bg-white p-3">
        <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
          Target station
        </h2>
        <div className="mt-2 flex flex-wrap gap-1">
          {STATIONS.map(([id, name]) => (
            <button key={id} onClick={() => setStation(id)}
              className={`rounded px-2.5 py-1.5 text-xs font-medium transition-colors
                ${station === id ? 'bg-teal-700 text-slate-50'
                                 : 'bg-slate-200 text-navy-700 hover:bg-slate-300'}`}>
              {name}
              {ISOLATED.has(id) && <span className="ml-1 opacity-60">&bull; isolated</span>}
            </button>
          ))}
        </div>
        <div className="mt-3 flex items-center gap-2">
          <label className="text-[11px] text-slate-500">Parameter</label>
          <select value={param} onChange={(e) => setParam(e.target.value)}
            className="rounded border border-slate-200 px-2 py-1 text-xs">
            {['temp', 'humidity', 'pressure', 'wind_speed'].map((p) =>
              <option key={p} value={p}>{p}</option>)}
          </select>
        </div>
      </section>

      <section className="rounded border border-slate-200 bg-white p-3">
        <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
          Sensor faults
        </h2>
        <p className="mt-1 text-[11px] text-slate-500">
          Isolated stations give the cleanest sensor-fault demo &mdash; no neighbour
          noise to argue with.
        </p>
        <div className="mt-2 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
          {SENSOR_FAULTS.map((f) => (
            <button key={f.kind}
              onClick={() => run(
                () => api.inject({ kind: f.kind, station_id: station, param,
                                   duration_ticks: 20 }),
                `${f.label} injected at ${station}`)}
              className="rounded border border-slate-200 px-3 py-2 text-left
                         transition-colors hover:border-teal-700 hover:bg-teal-700/5">
              <div className="text-xs font-medium text-navy-800">{f.label}</div>
              <div className="text-[11px] text-slate-500">{f.blurb}</div>
            </button>
          ))}
        </div>
      </section>

      <section className="rounded border border-slate-200 bg-white p-3">
        <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
          Regional weather event
        </h2>
        <p className="mt-1 text-[11px] text-slate-500">
          Not synthesized. The cluster's replay cursor jumps to a real historical
          window with a large departure from climatology, so every sensor at every
          station in the cluster moves together and stays physically consistent.
        </p>
        <div className="mt-2 flex gap-2">
          {[['NW', 'North-west (Delhi, Jaipur, Chandigarh)'],
            ['WC', 'West coast (Mumbai, Pune)']].map(([c, label]) => (
            <button key={c}
              onClick={() => run(
                () => api.inject({ kind: 'regional-event', cluster: c,
                                   duration_ticks: 12 }),
                `Regional event staged across ${c}`)}
              className="rounded border border-slate-200 px-3 py-2 text-left
                         transition-colors hover:border-teal-700 hover:bg-teal-700/5">
              <div className="text-xs font-medium text-navy-800">{label}</div>
            </button>
          ))}
        </div>
      </section>

      <section className="rounded border border-slate-200 bg-white p-3">
        <div className="flex items-center justify-between">
          <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
            Active faults ({info?.faults.length ?? 0})
          </h2>
          <button onClick={() => run(api.resetSim, 'All faults cleared')}
            className="rounded bg-navy-700 px-3 py-1.5 text-xs font-medium
                       text-slate-50 hover:bg-navy-600">
            Reset all
          </button>
        </div>
        {info && info.faults.length > 0 ? (
          <ul className="mt-2 divide-y divide-slate-200">
            {info.faults.map((f) => (
              <li key={f.fault_id}
                  className="flex items-center justify-between py-1.5 text-xs">
                <span className="text-navy-800">
                  {f.kind} &middot; {f.station_id} &middot; {f.param}
                  <span className="ml-2 text-slate-500">
                    tick {f.ticks}{f.duration_ticks ? ` / ${f.duration_ticks}` : ''}
                  </span>
                </span>
                <button onClick={() => run(() => api.clearFault(f.fault_id), 'Fault cleared')}
                  className="text-[11px] text-danger-700 hover:underline">
                  clear
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-2 text-[11px] text-slate-500">
            No faults injected. All stations reporting unmodified data.
          </p>
        )}
      </section>

      {msg && <p className="text-[11px] text-healthy-700">{msg}</p>}
      {err && <p className="text-[11px] text-danger-700">{err}</p>}
    </div>
  )
}
```

- [ ] **Step 2: Verify the Simulator page**

1. Open http://localhost:5173/simulator
2. Select Kolkata, click **Drift** — "Drift injected at CCU" appears and the fault is listed under Active faults with a rising tick count.
3. Switch to Dashboard — Kolkata escalates over ~30s and the alert shows `alert_type: Drift`.
4. Back on Simulator, click **Reset all** — the list empties.
5. Click **North-west** under Regional weather event — Delhi, Jaipur and Chandigarh all move on the Dashboard map together, and the resulting alert (if any) reads *Potential genuine meteorological event*, not a sensor fault.

- [ ] **Step 3: Commit**

```bash
git add frontend/src
git commit -m "feat(frontend): add the Simulator page"
```

---

### Task 9: Reports page

**Files:**
- Modify: `frontend/src/pages/Reports.tsx`
- Test: `frontend/src/pages/Reports.test.tsx`

**Interfaces:**
- Consumes: `api.alerts`, `api.acknowledge`, `api.overrideOptions`, `api.override`, `api.exportUrl`; `sortByPriority`; `SeverityBadge`
- Produces: the finished Reports route

- [ ] **Step 1: Write the failing test `frontend/src/pages/Reports.test.tsx`**

The override vocabulary must come from the server. This test proves the UI never invents it.

```tsx
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import Reports from './Reports'
import { api } from '../lib/api'
import type { AlertRow } from '../lib/types'

const alert: AlertRow = {
  alert_id: 7, station_id: 'CCU', station_name: 'Kolkata',
  timestamp: '2024-12-02T09:00:00', severity: 'Critical', alert_type: 'Drift',
  parameter: 'temp', observed_value: 18.6, expected_range: '15.0-19.0C',
  change: '-4.2C', anomaly_score: 0.925, likely_cause: 'SENSOR MALFUNCTION',
  confidence: 57.5, evidence: ['temporal deviation scores 1.00'],
  recommended_action: 'Dispatch a field technician.', acknowledged: false,
  status: 'open', training_signal: null,
}

beforeEach(() => {
  vi.restoreAllMocks()
  vi.spyOn(api, 'alerts').mockResolvedValue([alert])
})

describe('Reports', () => {
  it('renders one row per alert with its shape and verdict', async () => {
    render(<Reports />)
    expect(await screen.findByText('Kolkata')).toBeInTheDocument()
    expect(screen.getByText('Drift')).toBeInTheDocument()
    expect(screen.getByText(/sensor malfunction/i)).toBeInTheDocument()
  })

  it('fetches the override vocabulary from the server rather than hardcoding it', async () => {
    const spy = vi.spyOn(api, 'overrideOptions').mockResolvedValue({
      alert_id: 7, kind: 'fault', alert_type: 'Drift',
      reasons: ['Confirmed sensor fault', 'Known issue \u2013 already ticketed',
                'Incorrect severity'],
    })
    render(<Reports />)
    await userEvent.click(await screen.findByRole('button', { name: /override/i }))
    await waitFor(() => expect(spy).toHaveBeenCalledWith(7))
    expect(await screen.findByText('Confirmed sensor fault')).toBeInTheDocument()
    // The event-shaped reason must NOT appear for a Drift alert.
    expect(screen.queryByText(/genuine event/i)).not.toBeInTheDocument()
  })

  it('acknowledges an alert through the API', async () => {
    const spy = vi.spyOn(api, 'acknowledge')
      .mockResolvedValue({ ...alert, acknowledged: true, status: 'acknowledged' })
    render(<Reports />)
    await userEvent.click(await screen.findByRole('button', { name: /acknowledge/i }))
    await waitFor(() => expect(spy).toHaveBeenCalledWith(7))
  })
})
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `cd frontend && npm test`
Expected: FAIL — the placeholder Reports renders no such elements

- [ ] **Step 3: Write `frontend/src/pages/Reports.tsx`**

```tsx
import { useCallback, useEffect, useState } from 'react'
import SeverityBadge from '../components/SeverityBadge'
import { api, type AlertFilters } from '../lib/api'
import { sortByPriority } from '../lib/priority'
import { causeLabel } from '../lib/theme'
import type { AlertRow } from '../lib/types'

const SEVERITIES = ['', 'Critical', 'High', 'Suspicious']
const STATUSES = ['', 'open', 'acknowledged', 'overridden']
const STATIONS = ['', 'DEL', 'JAI', 'CHD', 'BOM', 'PNQ', 'BHO', 'CCU', 'MAA']

export default function Reports() {
  const [rows, setRows] = useState<AlertRow[]>([])
  const [filters, setFilters] = useState<AlertFilters>({})
  const [busy, setBusy] = useState<number | null>(null)
  const [overrideFor, setOverrideFor] = useState<number | null>(null)
  const [reasons, setReasons] = useState<string[]>([])
  const [err, setErr] = useState<string | null>(null)

  const load = useCallback(() => {
    api.alerts(filters).then(setRows).catch((e) => setErr(String(e)))
  }, [filters])

  useEffect(() => { load() }, [load])

  const openOverride = async (id: number) => {
    setErr(null)
    setOverrideFor(id)
    setReasons([])
    try {
      // Type-aware vocabulary is the server's decision, never the UI's.
      const opts = await api.overrideOptions(id)
      setReasons(opts.reasons)
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e))
    }
  }

  const submitOverride = async (id: number, reason: string) => {
    setBusy(id)
    try { await api.override(id, reason); setOverrideFor(null); load() }
    catch (e) { setErr(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(null) }
  }

  const acknowledge = async (id: number) => {
    setBusy(id)
    try { await api.acknowledge(id); load() }
    catch (e) { setErr(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(null) }
  }

  const Select = ({ label, value, options, onChange }: {
    label: string; value: string; options: string[]
    onChange: (v: string) => void
  }) => (
    <label className="flex items-center gap-1.5 text-[11px] text-slate-500">
      {label}
      <select value={value} onChange={(e) => onChange(e.target.value)}
        className="rounded border border-slate-200 px-2 py-1 text-xs text-navy-800">
        {options.map((o) => <option key={o} value={o}>{o || 'all'}</option>)}
      </select>
    </label>
  )

  return (
    <div className="space-y-3 p-4">
      <div className="flex flex-wrap items-center gap-3">
        <Select label="Severity" value={filters.severity ?? ''} options={SEVERITIES}
          onChange={(v) => setFilters((f) => ({ ...f, severity: v || undefined }))} />
        <Select label="Station" value={filters.station ?? ''} options={STATIONS}
          onChange={(v) => setFilters((f) => ({ ...f, station: v || undefined }))} />
        <Select label="Status" value={filters.status ?? ''} options={STATUSES}
          onChange={(v) => setFilters((f) => ({ ...f, status: v || undefined }))} />
        <a href={api.exportUrl(filters)}
           className="ml-auto rounded bg-teal-700 px-3 py-1.5 text-xs font-medium
                      text-slate-50 hover:bg-teal-600">
          Export CSV
        </a>
      </div>

      {err && <p className="text-[11px] text-danger-700">{err}</p>}

      <div className="overflow-x-auto rounded border border-slate-200 bg-white">
        <table className="w-full text-xs">
          <thead className="border-b border-slate-200 bg-slate-50 text-left
                            text-[11px] uppercase tracking-wide text-slate-500">
            <tr>
              {['Station', 'Severity', 'Shape', 'Verdict', 'Observed',
                'Expected', 'Score', 'Status', 'Actions'].map((h) =>
                <th key={h} className="whitespace-nowrap px-3 py-2 font-medium">{h}</th>)}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200">
            {sortByPriority(rows).map((a) => (
              <tr key={a.alert_id} className="align-top hover:bg-slate-50">
                <td className="px-3 py-2 font-medium text-navy-800">
                  {a.station_name ?? a.station_id}
                </td>
                <td className="px-3 py-2"><SeverityBadge severity={a.severity} /></td>
                <td className="px-3 py-2">
                  <span className="rounded bg-slate-200 px-1.5 py-0.5 text-[11px]
                                   font-medium text-navy-700">{a.alert_type}</span>
                </td>
                <td className="px-3 py-2 text-slate-500">{causeLabel(a.likely_cause)}</td>
                <td className="px-3 py-2 tabular-nums">
                  {a.observed_value ?? '--'} <span className="text-slate-400">
                    {a.parameter}</span>
                </td>
                <td className="px-3 py-2 tabular-nums text-slate-500">
                  {a.expected_range ?? '--'}
                </td>
                <td className="px-3 py-2 tabular-nums">{a.anomaly_score.toFixed(2)}</td>
                <td className="px-3 py-2">
                  <span className="text-slate-500">{a.status}</span>
                  {a.training_signal &&
                    <div className="text-[10px] text-slate-400">{a.training_signal}</div>}
                </td>
                <td className="px-3 py-2">
                  {a.status === 'overridden' ? (
                    <span className="text-[11px] text-slate-400">closed</span>
                  ) : (
                    <div className="flex flex-col gap-1">
                      <button disabled={busy === a.alert_id || a.acknowledged}
                        onClick={() => acknowledge(a.alert_id)}
                        className="rounded border border-slate-200 px-2 py-1 text-[11px]
                                   hover:bg-slate-100 disabled:opacity-40">
                        {a.acknowledged ? 'Acknowledged' : 'Acknowledge'}
                      </button>
                      <button disabled={busy === a.alert_id}
                        onClick={() => openOverride(a.alert_id)}
                        className="rounded border border-slate-200 px-2 py-1 text-[11px]
                                   hover:bg-slate-100 disabled:opacity-40">
                        Override
                      </button>
                      {overrideFor === a.alert_id && (
                        <div className="mt-1 rounded border border-slate-200 bg-slate-50 p-1.5">
                          {reasons.length === 0 ? (
                            <p className="text-[10px] text-slate-500">loading&hellip;</p>
                          ) : reasons.map((r) => (
                            <button key={r} onClick={() => submitOverride(a.alert_id, r)}
                              className="block w-full rounded px-1.5 py-1 text-left
                                         text-[11px] text-navy-700 hover:bg-white">
                              {r}
                            </button>
                          ))}
                          <button onClick={() => setOverrideFor(null)}
                            className="mt-0.5 block w-full px-1.5 py-0.5 text-left
                                       text-[10px] text-slate-400 hover:underline">
                            cancel
                          </button>
                        </div>
                      )}
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {rows.length === 0 &&
          <p className="px-3 py-6 text-center text-xs text-slate-500">
            No alerts match these filters.
          </p>}
      </div>
    </div>
  )
}
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `cd frontend && npm test`
Expected: PASS — 3 new tests (29 total)

- [ ] **Step 5: Verify the type-aware Override against the live backend**

This is the check that CLAUDE.md's Override taxonomy is honoured end to end.

1. Inject a **spike** on Kolkata via the Simulator page, wait for the alert.
2. On Reports, click **Override** on that row → the options must be
   *"Not an anomaly – genuine event"* and *"Correctly flagged"*.
3. Reset, inject a **stuck** fault on Kolkata, wait for the alert.
4. Click **Override** → the options must be *"Confirmed sensor fault"*,
   *"Known issue – already ticketed"*, *"Incorrect severity"*.
5. Pick one — the row's status becomes `overridden` and the reason shows beneath it.
6. Click **Export CSV** — the download contains an `alert_type` column and a
   `training_signal` column carrying the reason chosen.

- [ ] **Step 6: Run the whole suite and commit**

```bash
cd frontend && npm test && npx tsc --noEmit
git add frontend/src
git commit -m "feat(frontend): add the Reports page with type-aware override"
```

---

## Demo rehearsal checklist

Run this end to end before showing anyone. Each line maps to a spec claim.

- [ ] Backend up ~60s before starting, so the rolling window has filled and the map is mostly green.
- [ ] Dashboard: 8 stations, cluster links visible, Bhopal/Kolkata/Chennai unlinked.
- [ ] Simulator → Kolkata → **Drift**. Watch it escalate Suspicious → High → Critical over ~30s.
- [ ] Dashboard → click Kolkata → SkyGuard Explains shows temporal high, spatial held neutral at 0.50 with the "no neighbours" note, cross-sensor high, verdict *Sensor malfunction*.
- [ ] Simulator → **Reset all** → Simulator → **North-west** regional event.
- [ ] Dashboard → Delhi, Jaipur and Chandigarh all shift together; spatial score stays LOW; verdict is *Potential genuine meteorological event*. **This contrast is the pitch.**
- [ ] Reports → filter Severity=Critical → Override a Drift alert → confirm the fault-shaped reasons appear → Export CSV.
- [ ] Kill the backend mid-demo → the "Reconnecting" indicator appears and the UI recovers on its own when it returns.

## Deferred, with reasons

- **Email notification UI** — the backend sends mail when `SMTP_HOST` is set; there is nothing for the frontend to render.
- **`data_quality` on-schedule half** — backend gap already recorded in `claude.md`. The Dashboard shows the number it gets; it will read 100% until the backend tracks lateness.
- **Isolation Forest score display** — CLAUDE.md scopes it as a secondary signal only; it is not on the WebSocket payload.
