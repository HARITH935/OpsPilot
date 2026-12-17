import { useEffect, useState } from 'react'
import type { HealthSnapshot } from '../types/health'
import type { HealthSource } from './healthSource'

export type Health =
  | { status: 'loading' }
  | { status: 'ready'; snapshot: HealthSnapshot }
  | { status: 'error'; message: string }

export interface Timers {
  setInterval: (callback: () => void, ms: number) => unknown
  clearInterval: (handle: unknown) => void
}

// Loads the snapshot, then again every `source.refreshMs` (a recording has none). Plain function so it can be tested
// with fake timers: React only wires it up below. Returns what stops it.
//  - a refresh that fails keeps the last numbers (their time is on screen: a visitor sees how old they are) instead of
//    blanking the page for one dropped request; only a first load that fails is an error
//  - a refresh never starts while the previous one is still running, so a slow gateway can't pile up requests
export function watchHealth(
  source: HealthSource,
  onChange: (health: Health) => void,
  timers: Timers = { setInterval: (cb, ms) => setInterval(cb, ms), clearInterval: (h) => { clearInterval(h as number) } },
): () => void {
  let stopped = false // also covers StrictMode running effects twice in dev: the first run's answer is ignored
  let inFlight = false
  let haveData = false

  const load = () => {
    if (inFlight) return
    inFlight = true
    source
      .load()
      .then((snapshot) => {
        haveData = true
        if (!stopped) onChange({ status: 'ready', snapshot })
      })
      .catch((error: unknown) => {
        if (!stopped && !haveData) onChange({ status: 'error', message: error instanceof Error ? error.message : String(error) })
      })
      .finally(() => {
        inFlight = false
      })
  }

  load()
  const handle = source.refreshMs ? timers.setInterval(load, source.refreshMs) : undefined
  return () => {
    stopped = true
    if (handle !== undefined) timers.clearInterval(handle)
  }
}

export function useHealth(source: HealthSource): Health {
  const [health, setHealth] = useState<Health>({ status: 'loading' })
  useEffect(() => watchHealth(source, setHealth), [source])
  return health
}
