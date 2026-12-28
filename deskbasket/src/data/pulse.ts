import type { OrderEvent } from '../shared/bridge'
import { lastAttempts } from './trouble'

// The last few minutes of the shop as a picture: what happened to orders, and when the bad release was out
const LONGEST = 10 * 60_000 // ms
const SHORTEST = 60_000 // or the first order would stand alone at one end
const MOST = 30 // events

export interface Pulse {
  from: number // ms
  to: number
  ticks: { id: string; at: number; failed: boolean }[] // at: from 0 (the beginning) to 1 (now)
  fault: { from: number; to: number; started: boolean; fixed: boolean } | null // and whether both of its ends are in the picture
}

const timeOf = ({ payload }: OrderEvent): number => Date.parse(payload.occurredAt)

// Null: nothing has happened in the last ten minutes
export function pulseOf(events: OrderEvent[], fault: { from: number; to: number | null } | null, now: number): Pulse | null {
  const to = Math.max(now, ...events.map(timeOf)) // an order may be newer than the last look at the clock
  const shown = events.filter((event) => timeOf(event) >= to - LONGEST).slice(-MOST)
  const isOver = fault === null || (fault.to ?? to) < to - LONGEST
  const beginnings = shown.map(timeOf)
  // As long as there is room for it, the picture begins early enough to show how the fault began
  if (!isOver && shown.length < MOST) beginnings.push(Math.max(fault.from, to - LONGEST))
  if (beginnings.length === 0) return null
  const from = Math.min(to - SHORTEST, ...beginnings)
  const place = (time: number): number => (Math.min(Math.max(time, from), to) - from) / (to - from)
  return {
    from,
    to,
    ticks: shown.map((event) => ({ id: event.id, at: place(timeOf(event)), failed: event.type === 'order-failed' || event.type === 'order-cancelled' })),
    fault: isOver || (fault.to ?? to) <= from ? null : { from: place(fault.from), to: place(fault.to ?? to), started: fault.from >= from, fixed: fault.to !== null },
  }
}

export interface Counts {
  placed: number
  confirmed: number
  failed: number
  failedOfLastTen: number
}

export function countOrders(events: OrderEvent[]): Counts {
  const count = (type: OrderEvent['type'], among = events): number => among.filter((event) => event.type === type).length
  return { placed: count('order-placed'), confirmed: count('order-confirmed'), failed: count('order-failed'), failedOfLastTen: count('order-failed', lastAttempts(events, 10)) }
}
