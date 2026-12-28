import { MODE } from '../mode'
import { useNowUntil } from '../lib/time'
import type { OrderEvent } from '../shared/bridge'
import { useEvents, useFaultState } from './bridge'

// Is ordering having trouble? The shop can't look inside its backend. It knows how the last attempts to place an order went:
// one of three failed, and it says so, until three in a row were fine. A failed question about an order doesn't count.
const LOOKS_AT = 3
const OLD_NEWS_AFTER = 10 * 60_000 // ms: a failure from this morning says nothing about "right now"

// The last times somebody tried to place an order here
export const lastAttempts = (events: OrderEvent[], count: number): OrderEvent[] => events.filter(({ type }) => type === 'order-placed' || type === 'order-failed').slice(-count)

// Until when to say it, or null: there is no trouble. Failures up to `since` are over
export function troubleUntil(events: OrderEvent[], since: number): number | null {
  const attempts = lastAttempts(events, LOOKS_AT)
  const failures = attempts.filter(({ type, payload }) => type === 'order-failed' && Date.parse(payload.occurredAt) > since)
  const last = failures.at(-1)
  return last === undefined ? null : Date.parse(last.payload.occurredAt) + OLD_NEWS_AFTER
}

export function useTrouble(): boolean {
  const events = useEvents()
  const fault = useFaultState()
  // The demo's shop is well again as soon as OpsPilot's replay says so. That replay can't repair a real one
  const until = troubleUntil(events, MODE === 'demo' && fault.state === 'none' ? Date.parse(fault.since) : 0)
  return useNowUntil(until) < (until ?? 0)
}
