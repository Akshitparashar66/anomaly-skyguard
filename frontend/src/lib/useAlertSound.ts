import { useEffect, useRef } from 'react'
import type { AlertRow } from './types'

// Distinct pitch per band so an operator can identify severity without looking.
// Lower and more repetitions means worse.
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
  // Ramp rather than switch, or the speaker clicks audibly.
  gain.gain.setValueAtTime(0.0001, ctx.currentTime + delay)
  // A single sine at 0.15 was inaudible over a room, which makes the whole
  // toggle pointless. 0.6 leaves headroom against the destination's 1.0 ceiling,
  // so the tone stays clean rather than clipping into a rasp.
  gain.gain.exponentialRampToValueAtTime(0.6, ctx.currentTime + delay + 0.01)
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
    // Record whatever is already on screen so enabling the toggle does not
    // replay the whole backlog at once.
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

    try {
      ctxRef.current ??= new AudioContext()
      const ctx = ctxRef.current
      // Browsers block audio until a user gesture; the Dashboard toggle is it.
      if (ctx.state === 'suspended') void ctx.resume()
      for (let i = 0; i < tone.times; i++) {
        beep(ctx, tone.freq, tone.ms, i * ((tone.ms + 90) / 1000))
      }
    } catch {
      // A demo must never die because the browser refused to make a noise.
    }
  }, [alerts, enabled])
}
