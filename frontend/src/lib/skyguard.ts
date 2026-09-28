import { createContext, useContext } from 'react'
import type { HealthInfo, StationLive, StationRow } from './types'
import type { Live } from './useLive'

export interface Skyguard {
  live: Live
  /** Station states from the tick before this one, for reading deltas. */
  prevStations: StationLive[] | undefined
  rows: StationRow[]
  /** Last /stations poll succeeded. It reads the database, so it doubles as
   *  the database check. Null until the first poll settles. */
  rowsOk: boolean | null
  health: HealthInfo | null
  healthOk: boolean | null
  sound: boolean
  setSound: (on: boolean) => void
  /** Wall-clock time this page was opened. */
  openedAt: number
}

export const SkyguardContext = createContext<Skyguard | null>(null)

export function useSkyguard(): Skyguard {
  const ctx = useContext(SkyguardContext)
  if (!ctx) throw new Error('useSkyguard must be used inside <SkyguardProvider>')
  return ctx
}
