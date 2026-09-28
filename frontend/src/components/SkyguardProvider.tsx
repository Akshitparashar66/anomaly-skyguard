import { useEffect, useState, type ReactNode } from 'react'
import { api } from '../lib/api'
import { SkyguardContext } from '../lib/skyguard'
import type { HealthInfo, StationLive, StationRow } from '../lib/types'
import { useAlertSound } from '../lib/useAlertSound'
import { useLive } from '../lib/useLive'

/** The previous value of `value`, updated whenever `value` changes identity. */
function usePrevious<T>(value: T): T | undefined {
  const [pair, setPair] = useState<{ cur: T; prev: T | undefined }>({ cur: value, prev: undefined })
  if (pair.cur !== value) {
    setPair({ cur: value, prev: pair.cur })
    return pair.cur
  }
  return pair.prev
}

/** One live feed for the whole app. Every page used to open its own socket. */
export default function SkyguardProvider({ children }: { children: ReactNode }) {
  const live = useLive()
  const prevStations = usePrevious<StationLive[]>(live.stations)
  const [rows, setRows] = useState<StationRow[]>([])
  const [rowsOk, setRowsOk] = useState<boolean | null>(null)
  const [health, setHealth] = useState<HealthInfo | null>(null)
  const [healthOk, setHealthOk] = useState<boolean | null>(null)
  const [sound, setSound] = useState(false)
  const [openedAt] = useState(() => Date.now())

  // Mounted here rather than on the Dashboard, so an operator reading the
  // Reports page still hears a new Critical arrive.
  useAlertSound(live.alerts, sound)

  // health_score and data_quality are persisted, not carried on the socket.
  useEffect(() => {
    let alive = true
    const pull = () => api.stations()
      .then((r) => { if (alive) { setRows(r); setRowsOk(true) } })
      .catch(() => { if (alive) setRowsOk(false) })
    pull()
    const id = setInterval(pull, 10_000)
    return () => { alive = false; clearInterval(id) }
  }, [])

  useEffect(() => {
    let alive = true
    const pull = () => api.health()
      .then((h) => { if (alive) { setHealth(h); setHealthOk(true) } })
      .catch(() => { if (alive) setHealthOk(false) })
    pull()
    const id = setInterval(pull, 15_000)
    return () => { alive = false; clearInterval(id) }
  }, [])

  return (
    <SkyguardContext.Provider value={{
      live, prevStations, rows, rowsOk, health, healthOk, sound, setSound, openedAt,
    }}>
      {children}
    </SkyguardContext.Provider>
  )
}
