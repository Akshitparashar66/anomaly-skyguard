import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Bell, Search, Volume2, VolumeX } from 'lucide-react'
import { isLive } from '../lib/evidence'
import { sortByPriority } from '../lib/priority'
import { useSkyguard } from '../lib/skyguard'
import { feedAgo, formatClock, PARAM_LABEL, STATIONS } from '../lib/stations'
import { causeLabel, severityStyle } from '../lib/theme'
import { useNow } from '../lib/useNow'

const TEAM = 'SYNAPTIX'

function Divider() {
  return <span className="hidden h-8 w-px bg-slate-200 lg:block" />
}

function ago(ms: number): string {
  const s = ms / 1000
  if (s < 10) return `${s.toFixed(1)} sec ago`
  if (s < 60) return `${Math.round(s)} sec ago`
  return `${Math.round(s / 60)} min ago`
}

function FeedStatus() {
  const { live } = useSkyguard()
  const now = useNow(500)
  const age = live.lastMessageAt == null ? null : Math.max(0, now - live.lastMessageAt)
  // A socket can be open with nothing flowing through it -- that is a stalled
  // pipeline, and it should not read as Live.
  const stalled = age != null && age > 15_000
  const [label, pill] =
    !live.connected ? ['Reconnecting', 'bg-amber-50 text-amber-700']
    : stalled ? ['Stalled', 'bg-amber-50 text-amber-700']
    : ['Live', 'bg-green-50 text-green-700']

  return (
    <div className="flex items-center gap-4">
      <span className={`inline-flex items-center gap-2 rounded-lg px-2.5 py-1 text-[13px] font-semibold ${pill}`}>
        <span className={`h-2 w-2 rounded-full ${label === 'Live' ? 'bg-green-500' : 'bg-amber-500'}`} />
        {label}
      </span>
      <span className="hidden text-[13px] text-slate-500 xl:inline">
        Last ingestion: {age == null ? 'waiting for feed' : ago(age)}
      </span>
    </div>
  )
}

function Clock() {
  const now = useNow(15_000)
  return <span className="hidden text-[13px] text-slate-600 xl:inline">{formatClock(new Date(now))}</span>
}

type Hit = { key: string; station: string; title: string; sub: string; dot?: string }

function SearchBox() {
  const { live } = useSkyguard()
  const navigate = useNavigate()
  const [q, setQ] = useState('')
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(0)
  const input = useRef<HTMLInputElement>(null)

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        input.current?.focus()
        setOpen(true)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const hits = useMemo<Hit[]>(() => {
    const term = q.trim().toLowerCase()
    if (!term) return []
    const sev = new Map(live.stations.map((s) => [s.station_id, s.severity]))
    const stations: Hit[] = STATIONS
      .filter((m) => [m.name, m.id, m.region].some((f) => f.toLowerCase().includes(term)))
      .map((m) => ({
        key: `s-${m.id}`, station: m.id, title: m.name, sub: `${m.id} · ${m.region}, India`,
        dot: severityStyle(sev.get(m.id) ?? 'Normal').hex,
      }))
    const alerts: Hit[] = sortByPriority(live.alerts.filter(isLive))
      .filter((a) => [a.station_name ?? '', a.station_id, a.likely_cause, PARAM_LABEL[a.parameter], a.alert_type]
        .some((f) => f.toLowerCase().includes(term)))
      .slice(0, 5)
      .map((a) => ({
        key: `a-${a.alert_id}`, station: a.station_id,
        title: `${a.station_name ?? a.station_id} · ${causeLabel(a.likely_cause)}`,
        sub: `${a.severity} alert · ${PARAM_LABEL[a.parameter]}`,
        dot: severityStyle(a.severity).hex,
      }))
    return [...stations, ...alerts]
  }, [q, live.stations, live.alerts])

  const go = (h: Hit) => {
    navigate(`/?station=${h.station}`)
    setQ('')
    setOpen(false)
    input.current?.blur()
  }

  return (
    <div className="relative w-full max-w-md">
      <Search size={17} className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-400" />
      <input ref={input} value={q} placeholder="Search station, location or alert..."
        onChange={(e) => { setQ(e.target.value); setActive(0); setOpen(true) }}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onKeyDown={(e) => {
          if (e.key === 'ArrowDown') { e.preventDefault(); setActive((i) => Math.min(i + 1, hits.length - 1)) }
          else if (e.key === 'ArrowUp') { e.preventDefault(); setActive((i) => Math.max(i - 1, 0)) }
          else if (e.key === 'Enter' && hits[active]) go(hits[active])
          else if (e.key === 'Escape') { setOpen(false); input.current?.blur() }
        }}
        className="h-10 w-full rounded-lg border border-slate-200 bg-slate-50/60 pl-10 pr-16 text-sm
                   text-slate-800 placeholder:text-slate-400 focus:border-blue-400 focus:bg-white
                   focus:outline-none focus:ring-2 focus:ring-blue-100" />
      <kbd className="pointer-events-none absolute right-2.5 top-1/2 hidden -translate-y-1/2 rounded
                      border border-slate-200 bg-white px-1.5 py-0.5 font-sans text-[11px]
                      text-slate-500 sm:block">
        Ctrl K
      </kbd>

      {open && q.trim() && (
        <ul className="absolute left-0 right-0 top-12 z-[1100] overflow-hidden rounded-xl border
                       border-slate-200 bg-white py-1 shadow-lg">
          {hits.length === 0 ? (
            <li className="px-4 py-3 text-sm text-slate-500">No station or open alert matches "{q}".</li>
          ) : hits.map((h, i) => (
            <li key={h.key}>
              {/* mousedown, not click: the input's blur would close the list first. */}
              <button onMouseDown={(e) => { e.preventDefault(); go(h) }}
                onMouseEnter={() => setActive(i)}
                className={`flex w-full items-center gap-3 px-4 py-2 text-left
                            ${i === active ? 'bg-slate-50' : ''}`}>
                <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: h.dot }} />
                <span className="min-w-0">
                  <span className="block truncate text-sm font-medium text-slate-800">{h.title}</span>
                  <span className="block truncate text-xs text-slate-500">{h.sub}</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function NotificationBell() {
  const { live } = useSkyguard()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)

  const unacked = sortByPriority(live.alerts.filter((a) => a.status === 'open' && !a.acknowledged))

  useEffect(() => {
    if (!open) return
    const onDown = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', onDown)
    return () => document.removeEventListener('mousedown', onDown)
  }, [open])

  return (
    <div ref={box} className="relative">
      <button onClick={() => setOpen((o) => !o)} aria-label={`${unacked.length} unacknowledged alerts`}
        className="relative grid h-10 w-10 place-items-center rounded-lg text-slate-600 hover:bg-slate-100">
        <Bell size={21} />
        {unacked.length > 0 && (
          <span className="absolute right-1 top-1 grid h-[18px] min-w-[18px] place-items-center rounded-full
                           bg-red-600 px-1 text-[10px] font-bold text-white ring-2 ring-white">
            {unacked.length > 99 ? '99+' : unacked.length}
          </span>
        )}
      </button>

      {open && (
        <div className="absolute right-0 top-12 z-[1100] w-80 overflow-hidden rounded-xl border
                        border-slate-200 bg-white shadow-lg">
          <div className="border-b border-slate-100 px-4 py-3 text-sm font-semibold text-slate-800">
            Unacknowledged alerts
          </div>
          {unacked.length === 0 ? (
            <p className="px-4 py-6 text-center text-sm text-slate-500">Nothing waiting for review.</p>
          ) : (
            <ul className="max-h-80 overflow-auto">
              {unacked.slice(0, 8).map((a) => {
                const when = feedAgo(a.timestamp, live.timestamp)
                return (
                  <li key={a.alert_id}>
                    <button onClick={() => { navigate(`/?station=${a.station_id}`); setOpen(false) }}
                      className="flex w-full items-start gap-3 px-4 py-2.5 text-left hover:bg-slate-50">
                      <span className="mt-1.5 h-2.5 w-2.5 shrink-0 rounded-full"
                            style={{ background: severityStyle(a.severity).hex }} />
                      <span className="min-w-0">
                        <span className="block text-sm font-medium text-slate-800">
                          {a.station_name ?? a.station_id}
                          <span className="font-normal text-slate-500"> · {a.severity}</span>
                        </span>
                        <span className="block truncate text-xs text-slate-500">
                          {causeLabel(a.likely_cause)}{when ? ` · ${when}` : ''}
                        </span>
                      </span>
                    </button>
                  </li>
                )
              })}
            </ul>
          )}
          <button onClick={() => { navigate('/reports'); setOpen(false) }}
            className="block w-full border-t border-slate-100 px-4 py-2.5 text-center text-sm
                       font-medium text-blue-600 hover:bg-slate-50">
            Open alert log
          </button>
        </div>
      )}
    </div>
  )
}

export default function TopBar() {
  const { sound, setSound } = useSkyguard()
  return (
    <header className="flex h-[72px] shrink-0 items-center gap-4 border-b border-slate-200 bg-white px-4 sm:px-6">
      <SearchBox />
      <div className="ml-auto flex items-center gap-3 sm:gap-5">
        <FeedStatus />
        <Divider />
        <Clock />
        <Divider />
        <div className="flex items-center gap-1">
          <button onClick={() => setSound(!sound)}
            title={sound ? 'Alert sound on' : 'Alert sound off'}
            aria-label={sound ? 'Turn alert sound off' : 'Turn alert sound on'}
            className={`grid h-10 w-10 place-items-center rounded-lg hover:bg-slate-100
                        ${sound ? 'text-blue-600' : 'text-slate-400'}`}>
            {sound ? <Volume2 size={20} /> : <VolumeX size={20} />}
          </button>
          <NotificationBell />
        </div>
        <Divider />
        <div className="flex items-center gap-2.5">
          <span className="grid h-9 w-9 place-items-center rounded-full bg-slate-100 text-sm
                           font-semibold text-slate-600">
            {TEAM.slice(0, 2)}
          </span>
          <span className="hidden text-sm font-semibold tracking-wide text-slate-800 md:inline">{TEAM}</span>
        </div>
      </div>
    </header>
  )
}
