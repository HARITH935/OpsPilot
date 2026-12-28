import { randomText } from '../lib/random'
import { useNowUntil } from '../lib/time'
import { MODE } from '../mode'
import { asEvents, asFault, asMessage, asSeen, CHANNEL, EVENTS, FAULT, isActive, SEEN, VERSION, type ActiveFault, type BridgeMessage, type FaultState, type OrderEvent, type Seen } from '../shared/bridge'
import { lookAgain, read, useStored, write } from './storage'

// The shop's side of the connection to OpsPilot (shared/bridge.ts). It tells what happened to orders, and it reads whether
// the bad release is out. Without OpsPilot nothing is missing: the events wait in the storage, and there is no fault.
const MOST_EVENTS = 200

// Null in a browser without it. Then the storage's own event has to do, which reaches the other tabs a moment later
let channel: BroadcastChannel | null = null

// Called once, before the first page
export function openBridge(): void {
  if (!('BroadcastChannel' in window)) return
  channel = new BroadcastChannel(CHANNEL)
  channel.onmessage = ({ data }: MessageEvent<unknown>) => {
    const message = asMessage(data)
    if (message?.type === 'demo-reset') window.location.reload()
    else if (message !== null) lookAgain()
  }
}

const say = (message: BridgeMessage): void => {
  channel?.postMessage(message)
}

type News = { [Event in OrderEvent as Event['type']]: Omit<Event['payload'], 'mode' | 'occurredAt'> }

// Call it in the same piece of work (`alone`) that writes the order down: then no tab can close between the two
export function addEvent<Type extends OrderEvent['type']>(type: Type, about: string, occurredAt: string, news: News[Type]): void {
  const id = `${about}:${type}`
  const events = read(EVENTS, asEvents)
  if (events.some((event) => event.id === id)) return
  const event = { v: VERSION, id, type, payload: { mode: MODE, occurredAt, ...news } } as unknown as OrderEvent
  write(EVENTS, [...events, event].slice(-MOST_EVENTS))
  say(event)
}

export const useEvents = (): OrderEvent[] => useStored(EVENTS, asEvents)
export const useSeen = (): Seen => useStored(SEEN, asSeen)

export const faultNow = (): FaultState => read(FAULT, asFault)
export const useFaultState = (): FaultState => useStored(FAULT, asFault)
export function useFault(): ActiveFault | null {
  const fault = useFaultState()
  const now = useNowUntil(fault.state === 'active' ? Date.parse(fault.expiresAt) : null)
  return isActive(fault, now) ? fault : null
}

// The last time the bad release was out, in ms. `to` is null as long as it still is
export function useLastFault(): { from: number; to: number | null } | null {
  const fault = useFaultState()
  const isOut = useFault() !== null
  if (fault.startedAt === undefined) return null
  const end = fault.state === 'active' ? fault.expiresAt : fault.since // OpsPilot was closed, or said that it is over
  return { from: Date.parse(fault.startedAt), to: isOut ? null : Date.parse(end) }
}

// Everything pretend has just been thrown away: the other tabs, OpsPilot's too, start again with nothing
export function sayStartAgain(): void {
  say({ v: VERSION, id: randomText(16), type: 'demo-reset', payload: {} })
}
