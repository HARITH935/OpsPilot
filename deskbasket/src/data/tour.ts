import { useEffect } from 'react'
import type { FaultState, OrderEvent } from '../shared/bridge'
import { isRecord, isTime } from '../shared/guards'
import { useEvents, useFaultState } from './bridge'
import { setRecruiter } from './recruiter'
import { alone, forget, read, useStored, write } from './storage'

// The guided tour: six steps through the whole story, on both sites. A step is done when what it asks for has really
// happened: the tour only reads the news, and never touches an order or the bad release.
const NAME = 'tour'

export interface Tour {
  startedAt: string
  done: string[] // when each finished step happened, the first step first
}

const isSince = (time: string, after: number): boolean => Date.parse(time) >= after
const first = (type: OrderEvent['type'], after: number, events: OrderEvent[]): string | undefined =>
  events.find((event) => event.type === type && isSince(event.payload.occurredAt, after))?.payload.occurredAt

// What each step waits for, after the one before it: the time it happened, or undefined
const STEPS: ((after: number, events: OrderEvent[], fault: FaultState) => string | undefined)[] = [
  (after, events) => first('order-confirmed', after, events),
  (after, _, fault) => (fault.state === 'active' || isSince(fault.since, after) ? fault.startedAt : undefined), // perhaps it was out already
  (after, events) => first('order-failed', after, events),
  (after, events) => first('order-placed', after, events),
  (_after, _, fault) => (fault.state === 'none' ? fault.since : undefined),
  // One that was placed after the repair, and not one that was still under way
  (after, events) => {
    const placed = events.flatMap(({ type, payload }) => (type === 'order-placed' && isSince(payload.occurredAt, after) ? payload.orderId : []))
    return events.find(({ type, payload }) => type === 'order-confirmed' && placed.includes(payload.orderId))?.payload.occurredAt
  },
]
export const STEP_COUNT = STEPS.length

// The tour with every step that has been taken by now
export function goFurther(tour: Tour, events: OrderEvent[], fault: FaultState): Tour {
  const done = [...tour.done]
  for (const step of STEPS.slice(done.length)) {
    const after = Date.parse(done.at(-1) ?? tour.startedAt)
    const at = step(after, events, fault)
    if (at === undefined) break
    done.push(new Date(Math.max(Date.parse(at), after)).toISOString())
  }
  return done.length === tour.done.length ? tour : { ...tour, done }
}

const asTour = (stored: unknown): Tour | null =>
  isRecord(stored) && isTime(stored.startedAt) && Array.isArray(stored.done) && stored.done.every(isTime) && stored.done.length <= STEP_COUNT
    ? { startedAt: stored.startedAt, done: stored.done }
    : null

// Null: nobody takes the tour. What has been reached is written down, because the news it follows from doesn't stay for ever
export function useTour(): Tour | null {
  const stored = useStored(NAME, asTour)
  const events = useEvents()
  const fault = useFaultState()
  const now = stored === null ? null : goFurther(stored, events, fault)
  useEffect(() => {
    if (stored === null || goFurther(stored, events, fault) === stored) return
    void alone(() => {
      const tour = read(NAME, asTour) // another tab may have been faster, or have ended it
      if (tour !== null) write(NAME, goFurther(tour, events, fault))
    })
  }, [stored, events, fault])
  return now
}

// It tells of OpsPilot, so the shop shows what OpsPilot is told as well
export function startTour(): void {
  write(NAME, { startedAt: new Date().toISOString(), done: [] } satisfies Tour)
  setRecruiter(true)
}
export const endTour = (): void => {
  forget(NAME)
}

// For the tour's last words: how the visitor's own orders went since it began
export function countSince(startedAt: string, events: OrderEvent[]): { orders: number; failed: number } {
  const since = events.filter(({ payload }) => isSince(payload.occurredAt, Date.parse(startedAt)))
  const count = (type: OrderEvent['type']): number => since.filter((event) => event.type === type).length
  return { orders: count('order-placed'), failed: count('order-failed') }
}
