// What DeskBasket and OpsPilot tell each other. Both sites have the same address, so they share the browser's storage and
// its message channel. What counts lies in the storage. A message only says "something is new, look now": a tab that was
// closed or asleep has missed nothing, because it finds everything in the storage when it looks again.
//
// This file exists twice, in deskbasket/src/shared/ and in dashboard/src/lib/, because the two sites are built apart. A
// test in both of them fails when the copies differ.

export const CHANNEL = 'deskbasket-opspilot-v1'
export const VERSION = 1

// The names in the storage. The shop writes the events and reads the rest; OpsPilot does it the other way round
export const PREFIX = 'dbk.'
export const FAULT = 'fault'
export const EVENTS = 'events' // the newest 200, oldest first
export const SEEN = 'seen'

// ---------- OpsPilot to the shop ----------
// The bad release, while OpsPilot's replay is at the time it was out. All times are ISO 8601
export interface ActiveFault {
  state: 'active'
  faultId: string
  startedAt: string
  expiresAt: string // moved ahead while the replay is open: an OpsPilot that was closed must not leave the shop broken
}
export type FaultState = ActiveFault | { state: 'none'; since: string; startedAt?: string } // startedAt: of the one that ended then

// When OpsPilot read each event, by the event's id
export type Seen = Record<string, string>

// ---------- the shop to OpsPilot ----------
interface Happened {
  mode: 'demo' | 'live'
  occurredAt: string
}
type OrderPlaced = Message<'order-placed', Happened & { orderId: string; items: { sku: string; qty: number }[] }>
type OrderConfirmed = Message<'order-confirmed', Happened & { orderId: string; totalAmount: number | null }>
type OrderCancelled = Message<'order-cancelled', Happened & { orderId: string; reason: string }>
// The shop never took it: there is no order, only an attempt
type OrderFailed = Message<'order-failed', Happened & { attemptId: string; httpStatus: number | null; errorCode: string; itemCount: number }>
export type OrderEvent = OrderPlaced | OrderConfirmed | OrderCancelled | OrderFailed

// ---------- the messages ----------
interface Message<Type extends string, Payload> {
  v: typeof VERSION
  id: string // `${orderId}:${type}` for an order: the same news twice is one piece of news
  type: Type
  payload: Payload
}
export type BridgeMessage =
  | OrderEvent
  | Message<'fault-started', { faultId: string }>
  | Message<'fault-resolved', { faultId: string }>
  | Message<'events-seen', object>
  | Message<'demo-reset', object> // everything pretend is gone: every page starts again

// ---------- is it really one? ----------
type Unknown = Record<string, unknown>
const isRecord = (value: unknown): value is Unknown => typeof value === 'object' && value !== null && !Array.isArray(value)
const isText = (value: unknown): boolean => typeof value === 'string' && value !== ''
const isTime = (value: unknown): value is string => typeof value === 'string' && !Number.isNaN(Date.parse(value))
const isNumberOrNull = (value: unknown): boolean => value === null || typeof value === 'number'
const happened = ({ mode, occurredAt }: Unknown): boolean => (mode === 'demo' || mode === 'live') && isTime(occurredAt)

const EVENT_FITS: Record<OrderEvent['type'], (payload: Unknown) => boolean> = {
  'order-placed': ({ orderId, items }) => isText(orderId) && Array.isArray(items),
  'order-confirmed': ({ orderId, totalAmount }) => isText(orderId) && isNumberOrNull(totalAmount),
  'order-cancelled': ({ orderId, reason }) => isText(orderId) && isText(reason),
  'order-failed': ({ attemptId, httpStatus, errorCode, itemCount }) => isText(attemptId) && isNumberOrNull(httpStatus) && isText(errorCode) && typeof itemCount === 'number',
}
const FITS: Record<string, (payload: Unknown) => boolean> = {
  'fault-started': ({ faultId }) => isText(faultId),
  'fault-resolved': ({ faultId }) => isText(faultId),
  'events-seen': () => true,
  'demo-reset': () => true,
  ...Object.fromEntries(Object.entries(EVENT_FITS).map(([type, fits]) => [type, (payload: Unknown) => happened(payload) && fits(payload)])),
}

// Anything may come through the channel or lie in the storage: an older version, a newer one, a curious visitor's own
export function asMessage(value: unknown): BridgeMessage | null {
  if (!isRecord(value) || value.v !== VERSION || !isText(value.id) || !isRecord(value.payload)) return null
  return typeof value.type === 'string' && FITS[value.type]?.(value.payload) === true ? (value as unknown as BridgeMessage) : null
}

export const asEvents = (stored: unknown): OrderEvent[] =>
  Array.isArray(stored) ? stored.map(asMessage).filter((message): message is OrderEvent => message !== null && message.type in EVENT_FITS) : []

export function asFault(stored: unknown): FaultState {
  if (isRecord(stored) && stored.state === 'active' && isText(stored.faultId) && isTime(stored.startedAt) && isTime(stored.expiresAt)) return stored as unknown as ActiveFault
  const { since, startedAt }: Unknown = isRecord(stored) ? stored : {}
  return { state: 'none', since: isTime(since) ? since : new Date(0).toISOString(), ...(isTime(startedAt) ? { startedAt } : {}) }
}

export const asSeen = (stored: unknown): Seen =>
  isRecord(stored) ? Object.fromEntries(Object.entries(stored).filter((entry): entry is [string, string] => isTime(entry[1]))) : {}

// An expired fault is none
export const isActive = (fault: FaultState, now: number): fault is ActiveFault => fault.state === 'active' && Date.parse(fault.expiresAt) > now
