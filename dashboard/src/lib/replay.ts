import { useEffect, useState } from 'react'
import { asFault, FAULT, isActive, VERSION } from './bridge'
import { isObject } from './healthSource'
import { read, say, useShared, write } from './shopStore'
import type { Story, Try } from './story'

// The replay of the recorded bad release. All it remembers is when the visitor pressed what: everything on the page
// follows from that and from the clock. So a reload goes on where it was, and two tabs show the same.
const REPLAY = 'replay' // under the shop's prefix: "Reset demo data" there ends the replay too
const FAULT_LASTS = 5 * 60_000 // ms after the last sign of life from here
const SIGN_OF_LIFE = 60_000

export interface Replay {
  faultId: string
  startedAt: number // ms, like Date.now()
  firstAt: number | null // when the visitor said no to the first answer
  secondAt: number | null // and yes to the second
}

// Seconds after the press before. In the test run it took twelve minutes
const ALARM = 3
const FACTS = 5
const NEXT_FACT = 1.5
const ANSWER = 12
const BACK = 2
const HEALTHY = 6

type Which = 'first' | 'second'
export type What = 'released' | `${Which} ${'alarm' | 'fact' | 'answer' | 'decision'}` | 'back' | 'healthy'

export interface Progress {
  has: (what: What) => boolean
  count: (what: What) => number // facts come one by one
  recordedAt: string | null // the time in the recording that the replay has come to; null: not started
  next: number | null // when something new shows by itself; null: it waits for the visitor, or is over
}

const later = (at: number, seconds: number): number => at + seconds * 1000

export function progressOf(story: Story, replay: Replay | null, now: number): Progress {
  const due: { what: What; at: number; recorded: string }[] = []
  const looks = (which: Which, from: number, { alarmAt, facts, answerAt }: Try): void => {
    due.push({ what: `${which} alarm`, at: later(from, ALARM), recorded: alarmAt })
    facts.forEach((_, index) => due.push({ what: `${which} fact`, at: later(from, FACTS + index * NEXT_FACT), recorded: alarmAt }))
    due.push({ what: `${which} answer`, at: later(from, ANSWER), recorded: answerAt })
  }
  if (replay !== null) {
    due.push({ what: 'released', at: replay.startedAt, recorded: story.releasedAt })
    looks('first', replay.startedAt, story.first)
    if (replay.firstAt !== null) {
      due.push({ what: 'first decision', at: replay.firstAt, recorded: story.first.decisionAt })
      looks('second', replay.firstAt, story.second)
    }
    if (replay.secondAt !== null) {
      due.push({ what: 'second decision', at: replay.secondAt, recorded: story.second.decisionAt })
      due.push({ what: 'back', at: later(replay.secondAt, BACK), recorded: story.backAt })
      due.push({ what: 'healthy', at: later(replay.secondAt, HEALTHY), recorded: story.healthyAt })
    }
  }
  const reached = due.filter(({ at }) => at <= now)
  const next = due.find(({ at }) => at > now)
  const count = (what: What): number => reached.filter((each) => each.what === what).length
  return { has: (what) => count(what) > 0, count, recordedAt: reached.at(-1)?.recorded ?? null, next: next?.at ?? null }
}

const isTimeOrNull = (value: unknown): value is number | null => value === null || typeof value === 'number'
export const asReplay = (stored: unknown): Replay | null =>
  isObject(stored) && typeof stored.faultId === 'string' && typeof stored.startedAt === 'number' && isTimeOrNull(stored.firstAt) && isTimeOrNull(stored.secondAt)
    ? { faultId: stored.faultId, startedAt: stored.startedAt, firstAt: stored.firstAt, secondAt: stored.secondAt }
    : null

const replayNow = (): Replay | null => read(REPLAY, asReplay)
export const useReplay = (): Replay | null => useShared(REPLAY, asReplay)

// Each false when this browser keeps nothing: then there is no replay either
export function startReplay(): boolean {
  return write(REPLAY, { faultId: crypto.randomUUID(), startedAt: Date.now(), firstAt: null, secondAt: null } satisfies Replay)
}
export function goOn(after: Which): void {
  const replay = replayNow()
  if (replay !== null) write(REPLAY, after === 'first' ? { ...replay, firstAt: Date.now() } : { ...replay, secondAt: Date.now() })
}
export const stopReplay = (): boolean => write(REPLAY, null)

// ---------- the shop's trouble follows the replay ----------
// The bad version is out from the start of the replay until the old one is back
export const isOut = (replay: Replay | null, now: number): replay is Replay => replay !== null && (replay.secondAt === null || now < later(replay.secondAt, BACK))

// Writes down what the shop should know, if it isn't there already. The only place where OpsPilot writes `dbk.fault`
export function tellTheShop(replay: Replay | null, now: number): void {
  const fault = read(FAULT, asFault)
  if (isOut(replay, now)) {
    const { faultId, startedAt } = replay
    const isTold = isActive(fault, now) && fault.faultId === faultId
    if (isTold && Date.parse(fault.expiresAt) - now > FAULT_LASTS - SIGN_OF_LIFE) return
    write(FAULT, { state: 'active', faultId, startedAt: new Date(startedAt).toISOString(), expiresAt: new Date(now + FAULT_LASTS).toISOString() })
    if (!isTold) say({ v: VERSION, id: `${faultId}:fault-started`, type: 'fault-started', payload: { faultId } })
  } else if (fault.state === 'active') {
    write(FAULT, { state: 'none', since: new Date(now).toISOString(), startedAt: fault.startedAt })
    say({ v: VERSION, id: `${fault.faultId}:fault-resolved`, type: 'fault-resolved', payload: { faultId: fault.faultId } })
  }
}

// On every page, not only on the replay's: whoever reads an incident meanwhile still has the replay open. Told again every
// minute, because a shop that hears nothing for five takes the bad version for gone
export function useTellTheShop(): void {
  const replay = useReplay()
  useEffect(() => {
    const tell = (): void => {
      tellTheShop(replayNow(), Date.now())
    }
    tell()
    const again = setInterval(tell, SIGN_OF_LIFE)
    const back = replay?.secondAt == null ? undefined : setTimeout(tell, later(replay.secondAt, BACK) - Date.now())
    return () => {
      clearInterval(again)
      clearTimeout(back)
    }
  }, [replay])
}

// The time now, looked at again when `next` has come
export function useProgress(story: Story, replay: Replay | null): Progress {
  const [now, setNow] = useState(Date.now)
  const progress = progressOf(story, replay, now)
  const { next } = progress
  const latest = Math.max(replay?.startedAt ?? 0, replay?.firstAt ?? 0, replay?.secondAt ?? 0) // a press is news as well
  useEffect(() => {
    const at = latest > now ? latest : next
    if (at === null) return
    const timer = setTimeout(() => { setNow(Date.now()) }, at - Date.now())
    return () => {
      clearTimeout(timer)
    }
  }, [latest, next, now])
  return progress
}
