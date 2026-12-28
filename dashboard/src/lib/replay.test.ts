import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { asFault, asMessage, CHANNEL, isActive } from './bridge'
import { parseDetail } from './incidentDetail'
import { asReplay, goOn, isOut, progressOf, startReplay, stopReplay, tellTheShop, type Replay, type What } from './replay'
import { storyOf } from './story'

const file = JSON.parse(readFileSync(join(__dirname, '../../public/recorded/incidents.json'), 'utf8')) as { incidents: unknown[] }
const story = storyOf(file.incidents.map(parseDetail))
const T0 = Date.parse('2027-01-02T09:00:00Z')
const s = (seconds: number) => T0 + seconds * 1000

describe('what the page shows, and when', () => {
  const started: Replay = { faultId: 'f1', startedAt: T0, firstAt: null, secondAt: null }
  const rejected = { ...started, firstAt: s(60) }
  const approved = { ...rejected, secondAt: s(120) }
  const ALL: What[] = ['released', 'first alarm', 'first fact', 'first answer', 'first decision', 'second alarm', 'second fact', 'second answer', 'second decision', 'back', 'healthy']
  const shown = (replay: Replay | null, now: number) => ALL.filter(progressOf(story, replay, now).has)

  it('nothing before the start', () => {
    expect(shown(null, T0)).toEqual([])
    expect(progressOf(story, null, T0)).toMatchObject({ recordedAt: null, next: null })
  })

  it('one thing after the other, until OpsPilot has an answer', () => {
    expect(shown(started, T0)).toEqual(['released'])
    expect(progressOf(story, started, T0)).toMatchObject({ recordedAt: story.releasedAt, next: s(3) })
    expect(shown(started, s(3))).toEqual(['released', 'first alarm'])
    expect([5, 6.5, 8, 9.5].map((at) => progressOf(story, started, s(at)).count('first fact'))).toEqual([1, 2, 3, 4])
    expect(shown(started, s(12))).toEqual(ALL.slice(0, 4))
  })

  it('then it waits for the visitor, however long', () => {
    expect(progressOf(story, started, s(12))).toMatchObject({ recordedAt: story.first.answerAt, next: null })
    expect(shown(started, s(24 * 3600))).toEqual(ALL.slice(0, 4))
    expect(shown(rejected, s(60))).toEqual(ALL.slice(0, 5)) // the second look starts with the answer to the first
    expect(progressOf(story, rejected, s(60)).next).toBe(s(63))
    expect(shown(rejected, s(72))).toEqual(ALL.slice(0, 8))
    expect(progressOf(story, rejected, s(72)).next).toBeNull()
  })

  it('ends with the healthy shop', () => {
    expect(shown(approved, s(121))).toEqual(ALL.slice(0, 9))
    expect(shown(approved, s(122))).toEqual(ALL.slice(0, 10))
    expect(shown(approved, s(126))).toEqual(ALL)
    expect(progressOf(story, approved, s(126))).toMatchObject({ recordedAt: story.healthyAt, next: null })
  })

  it('and the bad version is out until the old one is back', () => {
    expect([null, started, rejected].map((replay) => isOut(replay, s(3600)))).toEqual([false, true, true])
    expect([121, 122].map((at) => isOut(approved, s(at)))).toEqual([true, false])
  })
})

it('of what lies in the storage, only a replay is one', () => {
  const replay = { faultId: 'f1', startedAt: T0, firstAt: null, secondAt: null }
  expect(asReplay({ ...replay, more: 1 })).toEqual(replay)
  for (const other of [undefined, null, 'f1', { ...replay, startedAt: 'now' }, { ...replay, firstAt: undefined }, { ...replay, faultId: 1 }]) expect(asReplay(other)).toBeNull()
})

describe('what the shop is told', () => {
  const stored = new Map<string, string>()
  const fault = () => asFault(JSON.parse(stored.get('dbk.fault') ?? 'null'))
  const replay = () => asReplay(JSON.parse(stored.get('dbk.replay') ?? 'null'))
  const tell = () => { tellTheShop(replay(), Date.now()) }

  beforeEach(() => {
    vi.useFakeTimers({ now: T0 })
    stored.clear()
    vi.stubGlobal('localStorage', {
      getItem: (key: string) => stored.get(key) ?? null,
      setItem: (key: string, value: string) => stored.set(key, value),
      removeItem: (key: string) => stored.delete(key),
    })
  })
  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('nothing, when no replay was ever started', () => {
    tell()
    expect([...stored.keys()]).toEqual([])
  })

  it('that the bad version is out, for five minutes at a time, as long as this page lives', () => {
    startReplay()
    tell()
    expect(fault()).toEqual({ state: 'active', faultId: replay()?.faultId, startedAt: '2027-01-02T09:00:00.000Z', expiresAt: '2027-01-02T09:05:00.000Z' })
    vi.setSystemTime(s(30))
    tell() // told half a minute ago: enough
    expect(fault()).toMatchObject({ expiresAt: '2027-01-02T09:05:00.000Z' })
    vi.setSystemTime(s(60))
    tell()
    expect(fault()).toMatchObject({ startedAt: '2027-01-02T09:00:00.000Z', expiresAt: '2027-01-02T09:06:00.000Z' })
  })

  it('again, when the page comes back after a long time', () => {
    startReplay()
    tell()
    vi.setSystemTime(s(3600))
    expect(isActive(fault(), Date.now())).toBe(false)
    tell()
    expect(isActive(fault(), Date.now())).toBe(true)
  })

  it('that it is over, two seconds after the right yes', () => {
    startReplay()
    goOn('first')
    tell()
    vi.setSystemTime(s(20))
    goOn('second')
    tell()
    expect(fault().state).toBe('active')
    vi.setSystemTime(s(22))
    tell()
    const over = { state: 'none', since: '2027-01-02T09:00:22.000Z', startedAt: '2027-01-02T09:00:00.000Z' } // the shop draws both times
    expect(fault()).toEqual(over)
    vi.setSystemTime(s(90))
    tell() // over is over: the time it ended stays
    expect(fault()).toEqual(over)
  })

  it('that it is over, when the visitor stops the replay', () => {
    startReplay()
    tell()
    stopReplay()
    tell()
    expect(fault().state).toBe('none')
    expect(stored.has('dbk.replay')).toBe(false)
  })

  it('and a second round is another fault', () => {
    startReplay()
    tell()
    const before = fault()
    startReplay()
    tell()
    expect(before.state === 'active' && fault().state === 'active').toBe(true)
    expect(fault()).not.toMatchObject({ faultId: before.state === 'active' ? before.faultId : '' })
  })

  it('a browser that keeps nothing has no replay', () => {
    vi.stubGlobal('localStorage', { getItem: () => { throw new Error('blocked') }, setItem: () => { throw new Error('blocked') } })
    expect(startReplay()).toBe(false)
    expect(() => { tellTheShop(null, Date.now()) }).not.toThrow()
  })
})

it('the messages keep to the contract', async () => {
  vi.stubGlobal('localStorage', { getItem: () => null, setItem: () => undefined, removeItem: () => undefined })
  vi.stubGlobal('window', { BroadcastChannel, addEventListener: () => undefined })
  vi.stubGlobal('document', { addEventListener: () => undefined })
  vi.resetModules()
  const { openShopChannel } = await import('./shopStore')
  const again = await import('./replay')
  const heard = new Promise((resolve) => {
    const other = new BroadcastChannel(CHANNEL)
    other.onmessage = ({ data }: MessageEvent<unknown>) => {
      other.close()
      resolve(data)
    }
  })
  openShopChannel()
  again.tellTheShop({ faultId: 'f1', startedAt: Date.now(), firstAt: null, secondAt: null }, Date.now())
  const message = asMessage(await heard)
  expect(message).toMatchObject({ v: 1, id: 'f1:fault-started', type: 'fault-started', payload: { faultId: 'f1' } })
  vi.unstubAllGlobals()
})
