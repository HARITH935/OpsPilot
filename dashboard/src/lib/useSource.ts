import { useEffect, useState } from 'react'

// What a page shows while it asks a source for its data
export type Loadable<T> = { status: 'loading' } | { status: 'ready'; data: T } | { status: 'error'; message: string }

export interface Source<T> {
  load(): Promise<T>
  refreshMs?: number // ask again this often; absent = the data never changes (a recording)
}

export interface Timers {
  setInterval: (callback: () => void, ms: number) => unknown
  clearInterval: (handle: unknown) => void
}

const realTimers: Timers = {
  setInterval: (cb, ms) => setInterval(cb, ms),
  clearInterval: (h) => {
    clearInterval(h as number)
  },
}

// Loads the data, then again every `source.refreshMs`. Plain function so it can be tested with fake timers: React only
// wires it up below. Returns what stops it.
//  - a refresh that fails keeps the last data (its time is on screen: a visitor sees how old it is) instead of blanking
//    the page for one dropped request; only a first load that fails is an error
//  - a refresh never starts while the previous one is still running, so a slow gateway can't pile up requests
export function watchSource<T>(source: Source<T>, onChange: (state: Loadable<T>) => void, timers: Timers = realTimers): () => void {
  let stopped = false // also covers StrictMode running effects twice in dev: the first run's answer is ignored
  let inFlight = false
  let haveData = false

  const load = () => {
    if (inFlight) return
    inFlight = true
    source
      .load()
      .then((data) => {
        haveData = true
        if (!stopped) onChange({ status: 'ready', data })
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

export function useSource<T>(source: Source<T>): Loadable<T> {
  const [state, setState] = useState<Loadable<T>>({ status: 'loading' })
  useEffect(() => watchSource(source, setState), [source])
  return state
}
