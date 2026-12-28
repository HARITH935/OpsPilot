import { toCents } from '../../lib/money'
import type { CancelReason, CreateOrderInput, Order, OrderProgress } from '../../shared/types'

// How a pretend order goes through the shop, the way the real one does: stock is reserved, payment is taken, the order is
// confirmed, or it is cancelled and everything is given back. All of it is worked out from the time, by whoever looks:
// nothing runs in between, and nothing is written down but the order itself. So a reload, a closed tab or a sleeping
// laptop never stops an order, and two tabs can't take the same step twice.
export const RESERVED_AFTER = 1500 // ms after the order was accepted
export const PAID_AFTER = 3000
export const CONFIRMED_AFTER = 4500
export const TIMED_OUT_AFTER = 30_000

// What the test page can ask for (#/test-controls), so that every message can be seen. Never set by the shop itself
export const NEXT_RESULTS = ['normal', 'out-of-stock', 'unknown-product', 'payment-fails', 'timeout', 'server-error'] as const
export type NextResult = (typeof NEXT_RESULTS)[number]

export interface PretendOrder extends Order {
  progress: OrderProgress
  stepTimes: Partial<Record<OrderProgress, string>>
  idempotencyKey: string
  fate: NextResult
}

export type Stock = Record<string, { stock: number; reserved: number }>
export interface World {
  orders: PretendOrder[]
  stock: Stock
}

type PriceOf = (sku: string) => number

const iso = (time: number): string => new Date(time).toISOString()

export const accept = (id: string, input: CreateOrderInput, idempotencyKey: string, fate: NextResult, now: number): PretendOrder => ({
  id,
  status: 'PENDING',
  totalAmount: null,
  cancelReason: null,
  items: input.items,
  createdAt: iso(now),
  updatedAt: iso(now),
  progress: 1,
  stepTimes: { 1: iso(now) },
  idempotencyKey,
  fate,
})

// The shop as it is by now: every step that has fallen due, one after the other. Of two orders for the last desk mat, the
// earlier one gets it.
export function advance(world: World, now: number, priceOf: PriceOf): World {
  let current = world
  for (let step = soonest(world); step !== undefined && step.at <= now; step = soonest(current)) {
    const { order, stock } = step.take(current.stock, priceOf)
    current = { stock, orders: current.orders.map((each) => (each.id === order.id ? order : each)) }
  }
  return current
}

// When something changes next, or null: every order is finished
export const nextChange = (world: World): number | null => soonest(world)?.at ?? null

const soonest = ({ orders }: World): Step | undefined => orders.flatMap((order) => nextStep(order) ?? []).sort((a, b) => a.at - b.at)[0]

interface Step {
  at: number
  take: (stock: Stock, priceOf: PriceOf) => { order: PretendOrder; stock: Stock }
}

function nextStep(order: PretendOrder): Step | null {
  if (order.status !== 'PENDING') return null
  const accepted = Date.parse(order.createdAt)
  if (order.progress === 1) return { at: accepted + RESERVED_AFTER, take: (stock, priceOf) => reserve(order, accepted + RESERVED_AFTER, stock, priceOf) }
  if (order.fate === 'timeout') return { at: accepted + TIMED_OUT_AFTER, take: (stock) => cancel(order, 'TIMEOUT', accepted + TIMED_OUT_AFTER, give(back, order, stock)) }
  if (order.progress === 2) {
    const at = accepted + PAID_AFTER
    if (order.fate === 'payment-fails') return { at, take: (stock) => cancel(order, 'PAYMENT_FAILED', at, give(back, order, stock)) }
    return { at, take: (stock) => ({ order: reach(order, 3, at), stock }) }
  }
  const at = accepted + CONFIRMED_AFTER
  return { at, take: (stock) => ({ order: { ...reach(order, 4, at), status: 'CONFIRMED' }, stock: give(away, order, stock) }) }
}

function reserve(order: PretendOrder, at: number, stock: Stock, priceOf: PriceOf): { order: PretendOrder; stock: Stock } {
  if (order.fate === 'unknown-product' || order.items.some(({ sku }) => stock[sku] === undefined)) return cancel(order, 'UNKNOWN_PRODUCT', at, stock)
  const short = order.items.some(({ sku, qty }) => qty > available(stock, sku)) // one line too many, and none is reserved
  if (order.fate === 'out-of-stock' || short) return cancel(order, 'OUT_OF_STOCK', at, stock)
  const cents = order.items.reduce((sum, { sku, qty }) => sum + qty * toCents(priceOf(sku)), 0)
  return { order: { ...reach(order, 2, at), totalAmount: cents / 100 }, stock: give(hold, order, stock) }
}

const reach = (order: PretendOrder, progress: OrderProgress, at: number): PretendOrder => ({
  ...order,
  progress,
  stepTimes: { ...order.stepTimes, [progress]: iso(at) },
  updatedAt: iso(at),
})

const cancel = (order: PretendOrder, cancelReason: CancelReason, at: number, stock: Stock): { order: PretendOrder; stock: Stock } => ({
  order: { ...order, status: 'CANCELLED', cancelReason, updatedAt: iso(at) },
  stock,
})

type Move = (shelf: { stock: number; reserved: number }, qty: number) => { stock: number; reserved: number }
const hold: Move = ({ stock, reserved }, qty) => ({ stock, reserved: reserved + qty })
const back: Move = ({ stock, reserved }, qty) => ({ stock, reserved: reserved - qty })
const away: Move = ({ stock, reserved }, qty) => ({ stock: stock - qty, reserved: reserved - qty })

function give(move: Move, order: PretendOrder, stock: Stock): Stock {
  const moved = { ...stock }
  for (const { sku, qty } of order.items) {
    const shelf = moved[sku]
    if (shelf !== undefined) moved[sku] = move(shelf, qty)
  }
  return moved
}

export const available = (stock: Stock, sku: string): number => {
  const shelf = stock[sku]
  return shelf === undefined ? 0 : Math.max(0, shelf.stock - shelf.reserved)
}
