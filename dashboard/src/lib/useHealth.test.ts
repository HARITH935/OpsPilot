import { describe, expect, it, vi } from 'vitest'
import type { HealthSnapshot } from '../types/health'
import type { HealthSource } from './healthSource'
import { watchHealth, type Health, type Timers } from './useHealth'

const snap = (name: string): HealthSnapshot => ({
  provenance: { kind: 'live', capturedAt: '2026-12-17T10:00:00Z', note: 'n' },
  services: [{ name, requestsPerSecond: 1, errorShare: 0, p95Seconds: 0.1 }],
  links: [],
})

// Timers we fire by hand, so a test decides when the next refresh happens
function manualTimers() {
  const callbacks: Array<() => void> = []
  const cleared: unknown[] = []
  const timers: Timers = {
    setInterval: (callback) => {
      callbacks.push(callback)
      return callbacks.length
    },
    clearInterval: (handle) => {
      cleared.push(handle)
    },
  }
  const tick = () => {
    callbacks.forEach((cb) => {
      cb()
    })
  }
  return { timers, tick, cleared, started: callbacks }
}

const flush = () => new Promise((resolve) => setTimeout(resolve, 0)) // let promise callbacks run

describe('watchHealth', () => {
  it('a recording is loaded once and never refreshed', async () => {
    const load = vi.fn(() => Promise.resolve(snap('a')))
    const { timers, started } = manualTimers()
    const seen: Health[] = []
    watchHealth({ load }, (h) => seen.push(h), timers)
    await flush()
    expect(seen).toEqual([{ status: 'ready', snapshot: snap('a') }])
    expect(started).toHaveLength(0) // no timer without refreshMs
  })

  it('a live source is asked again on every tick, and the page gets each answer', async () => {
    let n = 0
    const source: HealthSource = { refreshMs: 15_000, load: () => Promise.resolve(snap(`call-${String(++n)}`)) }
    const { timers, tick } = manualTimers()
    const seen: Health[] = []
    watchHealth(source, (h) => seen.push(h), timers)
    await flush()
    tick()
    await flush()
    expect(seen.map((h) => (h.status === 'ready' ? h.snapshot.services[0]?.name : h.status))).toEqual(['call-1', 'call-2'])
  })

  it('a first load that fails is an error', async () => {
    const source: HealthSource = { load: () => Promise.reject(new Error('boom')) }
    const seen: Health[] = []
    watchHealth(source, (h) => seen.push(h), manualTimers().timers)
    await flush()
    expect(seen).toEqual([{ status: 'error', message: 'boom' }])
  })

  it('a refresh that fails keeps the last numbers instead of blanking the page', async () => {
    const answers = [() => Promise.resolve(snap('first')), () => Promise.reject(new Error('gateway down'))]
    const source: HealthSource = { refreshMs: 1, load: () => (answers.shift() ?? (() => Promise.reject(new Error('x'))))() }
    const { timers, tick } = manualTimers()
    const seen: Health[] = []
    watchHealth(source, (h) => seen.push(h), timers)
    await flush()
    tick()
    await flush()
    expect(seen).toHaveLength(1) // nothing new was shown, and in particular no error
    expect(seen[0]?.status).toBe('ready')
  })

  it('does not start a refresh while the previous request is still running', async () => {
    let resolve: (s: HealthSnapshot) => void = () => undefined
    const load = vi.fn(() => new Promise<HealthSnapshot>((r) => { resolve = r }))
    const { timers, tick } = manualTimers()
    watchHealth({ refreshMs: 1, load }, () => undefined, timers)
    tick()
    tick()
    expect(load).toHaveBeenCalledTimes(1) // a slow gateway must not pile up requests
    resolve(snap('a'))
    await flush()
    tick()
    expect(load).toHaveBeenCalledTimes(2)
  })

  it('stopping clears the timer and drops an answer that arrives later', async () => {
    let resolve: (s: HealthSnapshot) => void = () => undefined
    const load = () => new Promise<HealthSnapshot>((r) => { resolve = r })
    const { timers, cleared } = manualTimers()
    const seen: Health[] = []
    const stop = watchHealth({ refreshMs: 1, load }, (h) => seen.push(h), timers)
    stop()
    expect(cleared).toHaveLength(1)
    resolve(snap('late'))
    await flush()
    expect(seen).toEqual([])
  })
})
