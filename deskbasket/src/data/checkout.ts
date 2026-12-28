import { useSyncExternalStore } from 'react'
import { randomText } from '../lib/random'
import { isRecord } from '../shared/guards'
import type { ApiError, CartLine, CheckoutAttempt } from '../shared/types'
import { addEvent } from './bridge'
import { cartNow, emptyCart, useCart } from './cart'
import { asShopError, type ShopError } from './errors'
import { source } from './index'
import { rememberOrder } from './myOrders'
import { alone, forget, read, useStored, write } from './storage'

// Placing the order in the cart. An order gets a key before it is sent, and keeps it until the shop has answered with an
// order: however often it is sent, by an impatient finger or after a lost answer, the shop makes one order of it.
const ATTEMPT = 'checkout'
const WAIT_IF_NOT_TOLD = 5 // seconds, after "too many requests"
const LONGEST_WAIT = 60

const asAttempt = (stored: unknown): CheckoutAttempt | null =>
  isRecord(stored) && typeof stored.idempotencyKey === 'string' && typeof stored.cart === 'string' ? { idempotencyKey: stored.idempotencyKey, cart: stored.cart } : null
const asCustomer = (stored: unknown): string | null => (typeof stored === 'string' && /^guest-[a-z0-9]{12}$/.test(stored) ? stored : null)

const contentOf = (lines: CartLine[]): string => lines.map(({ sku, qty }) => `${sku}:${String(qty)}`).sort().join(' ')

type Placing = { state: 'ready' | 'sending' } | { state: 'failed'; cart: string; error: ApiError; againAt: number | null }

let now: Placing = { state: 'ready' }
const listeners = new Set<() => void>()
function set(next: Placing): void {
  now = next
  for (const listener of listeners) listener()
}

// `accepted` is told the order's number before the cart is emptied: an empty cart sends the checkout page's visitor away
export async function placeOrder(accepted: (orderId: string) => void): Promise<void> {
  if (now.state === 'sending') return // the second tap of a double tap
  set({ state: 'sending' })
  const items = cartNow()
  const cart = contentOf(items)
  const earlier = read(ATTEMPT, asAttempt)
  const attempt = earlier?.cart === cart ? earlier : { idempotencyKey: randomText(32), cart }
  write(ATTEMPT, attempt)
  try {
    const { orderId } = await source.createOrder({ customerId: customer(), items }, attempt.idempotencyKey)
    await rememberOrder(orderId, items)
    forget(ATTEMPT)
    set({ state: 'ready' })
    accepted(orderId)
    if (contentOf(cartNow()) === cart) emptyCart() // unless something else has been put in meanwhile
  } catch (thrown) {
    const error = asShopError(thrown)
    if (error.kind === 'rejected') forget(ATTEMPT) // this order will never be taken
    const wait = error.kind === 'rate-limited' ? Math.min(error.retryAfterSeconds ?? WAIT_IF_NOT_TOLD, LONGEST_WAIT) : null
    set({ state: 'failed', cart, error, againAt: wait === null ? null : Date.now() + wait * 1000 })
    if (isTheShops(error)) await alone(() => { tellOfFailure(error, items) })
  }
}

// The shop's own failure, and nothing the customer did: not an order it refuses, too many of them, or a missing connection
const isTheShops = ({ kind, code }: ShopError): boolean => ['server', 'network', 'unexpected'].includes(kind) && code !== 'OFFLINE'

function tellOfFailure({ httpStatus, code }: ShopError, items: CartLine[]): void {
  const attemptId = randomText(16) // every try is one, also when the order is the same
  const itemCount = items.reduce((sum, { qty }) => sum + qty, 0)
  addEvent('order-failed', attemptId, new Date().toISOString(), { attemptId, httpStatus, errorCode: code, itemCount })
}

// A made-up name for the backend, which wants one for every order. It stands for this browser, not for a person
function customer(): string {
  const known = read('customerId', asCustomer)
  if (known !== null) return known
  const made = `guest-${randomText(12)}`
  write('customerId', made)
  return made
}

// unsure: the page was left or reloaded while an order was on its way, and nobody saw the answer
export type Checkout = { state: 'ready' | 'sending' | 'unsure' } | { state: 'failed'; error: ApiError; againAt: number | null }

export function useCheckout(): Checkout {
  const cart = contentOf(useCart())
  const attempt = useStored(ATTEMPT, asAttempt)
  const placing = useSyncExternalStore(
    (listener) => {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },
    () => now,
  )
  if (placing.state === 'sending') return placing
  if (placing.state === 'failed' && placing.cart === cart) return placing
  return { state: attempt?.cart === cart ? 'unsure' : 'ready' }
}
