import { useEffect, useReducer, useRef, useState } from 'react'
import { api, BACKEND } from './api'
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

/** Highest alert id the backfill returned, or null if any part of it failed:
 *  with no baseline, every alert on screen would count as new since page load. */
export function seedBaseline(results: PromiseSettledResult<AlertRow[]>[]): number | null {
  if (results.some((r) => r.status === 'rejected')) return null
  return results.reduce((m, r) => (r.status === 'fulfilled'
    ? r.value.reduce((n, a) => Math.max(n, a.alert_id), m) : m), 0)
}

export function liveReducer(state: LiveState, msg: WsMessage): LiveState {
  switch (msg.type) {
    case 'seed':
      return { ...state, alerts: mergeAlerts(state.alerts, msg.alerts) }
    case 'alerts':
      return { ...state, alerts: mergeAlerts(state.alerts, msg.alerts),
               faults: msg.faults }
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
  // Wall-clock arrival of the last message: how fresh the feed is, as opposed
  // to state.timestamp, which is the archive hour the replay is on.
  const [lastMessageAt, setLastMessageAt] = useState<number | null>(null)
  // Highest alert id already open when this page loaded, so "new since" counts
  // only what arrived while the operator was watching. Null until known.
  const [seedMaxId, setSeedMaxId] = useState<number | null>(null)
  const wsRef = useRef<WebSocket | null>(null)

  useEffect(() => {
    let closed = false
    let retry: ReturnType<typeof setTimeout>
    let keepalive: ReturnType<typeof setInterval>

    const connect = () => {
      // Same split as api.ts: same-origin (proxied) in dev, BACKEND's own
      // origin -- with http(s) swapped for ws(s) -- once it is set at deploy.
      const wsOrigin = BACKEND
        ? BACKEND.replace(/^http/, 'ws')
        : `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}`
      const ws = new WebSocket(`${wsOrigin}/live`)
      wsRef.current = ws

      ws.onopen = () => {
        // StrictMode mounts effects twice in dev. Closing a socket that is still
        // CONNECTING logs a warning on every page load, so defer the close to
        // here where the socket is actually open.
        if (closed) { ws.close(); return }
        setConnected(true)
        // The server blocks on receive_text(); without traffic it cannot
        // detect a dead client promptly.
        keepalive = setInterval(() => {
          if (ws.readyState === WebSocket.OPEN) ws.send('ping')
        }, 25_000)
      }
      ws.onmessage = (e) => {
        try {
          dispatch(JSON.parse(e.data) as WsMessage)
          setLastMessageAt(Date.now())
        } catch { /* ignore junk */ }
      }
      ws.onclose = () => {
        clearInterval(keepalive)
        // StrictMode leaves a superseded socket behind. Its close event must not
        // mark the connection down -- the socket that replaced it is live, and
        // the banner would read "Reconnecting" while data is visibly flowing.
        if (wsRef.current !== ws) return
        setConnected(false)
        // Backend restarts constantly under --reload; reconnect quietly.
        if (!closed) retry = setTimeout(connect, 2000)
      }
      ws.onerror = () => ws.close()
    }

    connect()
    // The WebSocket only pushes alerts raised since this client connected, so a
    // dashboard opened mid-demo would show an empty feed while faults are open.
    // Acknowledged alerts are still actionable (they can be overridden), so
    // they are backfilled too.
    Promise.allSettled([api.alerts({ status: 'open' }), api.alerts({ status: 'acknowledged' })])
      .then((results) => {
        if (closed) return
        const alerts = results.flatMap((r) => (r.status === 'fulfilled' ? r.value : []))
        dispatch({ type: 'seed', alerts })
        setSeedMaxId(seedBaseline(results))
      })

    return () => {
      closed = true
      clearTimeout(retry)
      clearInterval(keepalive)
      const ws = wsRef.current
      if (ws && ws.readyState === WebSocket.OPEN) ws.close()
    }
  }, [])

  return { ...state, connected, lastMessageAt, seedMaxId }
}

export type Live = ReturnType<typeof useLive>
