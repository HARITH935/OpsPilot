import { describe, expect, it } from 'vitest'
import { accept, advance, nextChange, type NextResult, type PretendOrder, type Stock, type World } from './engine'

const START = Date.parse('2026-12-28T10:00:00.000Z')
const priceOf = (sku: string): number => (sku === 'MAT' ? 24.99 : 29.99)
const stock: Stock = { MAT: { stock: 3, reserved: 0 }, MOUSE: { stock: 800, reserved: 0 } }
let count = 0
const order = (qty: number, { sku = 'MAT', fate = 'normal', after = 0 }: { sku?: string; fate?: NextResult; after?: number } = {}): PretendOrder => {
  count += 1
  return accept(`order-${String(count)}`, { customerId: 'guest', items: [{ sku, qty }] }, `key-${String(count)}`, fate, START + after)
}
const at = (ms: number, ...orders: PretendOrder[]): World => advance({ orders, stock }, START + ms, priceOf)
const statusOf = (world: World) => world.orders.map(({ status, cancelReason }) => cancelReason ?? status)

describe('a pretend order', () => {
  it('reaches a step every 1.5 seconds and is confirmed after 4.5', () => {
    const one = order(2)
    expect([0, 1499, 1500, 2999, 3000, 4499, 4500, 90_000].map((ms) => at(ms, one).orders[0]?.progress)).toEqual([1, 1, 2, 2, 3, 3, 4, 4])
    expect(at(4500, one).orders[0]).toMatchObject({
      status: 'CONFIRMED',
      totalAmount: 49.98,
      updatedAt: '2026-12-28T10:00:04.500Z',
      stepTimes: { 1: '2026-12-28T10:00:00.000Z', 2: '2026-12-28T10:00:01.500Z', 3: '2026-12-28T10:00:03.000Z', 4: '2026-12-28T10:00:04.500Z' },
    })
  })

  it('has no price before its items are reserved', () => {
    expect(at(1499, order(2)).orders[0]?.totalAmount).toBeNull()
    expect(at(1500, order(2)).orders[0]?.totalAmount).toBe(49.98)
  })

  it('holds its items, then takes them', () => {
    expect(at(1000, order(2)).stock.MAT).toEqual({ stock: 3, reserved: 0 })
    expect(at(2000, order(2)).stock.MAT).toEqual({ stock: 3, reserved: 2 })
    expect(at(5000, order(2)).stock.MAT).toEqual({ stock: 1, reserved: 0 })
  })

  it('comes out the same whether somebody watched or came back an hour later', () => {
    const one = order(2)
    const watched = [500, 1500, 2100, 3300, 4600].reduce((world, ms) => advance(world, START + ms, priceOf), at(0, one))
    expect(at(3_600_000, one)).toEqual(watched)
  })

  it('says when it changes next, and that it is finished', () => {
    const one = order(1)
    expect([0, 2000, 3500].map((ms) => (nextChange(at(ms, one)) ?? 0) - START)).toEqual([1500, 3000, 4500])
    expect(nextChange(at(5000, one))).toBeNull()
  })
})

describe('an order that can\'t be', () => {
  it('is cancelled when there isn\'t enough, and holds nothing, not even of its other items', () => {
    const both: PretendOrder = { ...order(4), items: [{ sku: 'MOUSE', qty: 1 }, { sku: 'MAT', qty: 4 }] }
    const world = at(2000, both)
    expect(statusOf(world)).toEqual(['OUT_OF_STOCK'])
    expect(world.stock).toEqual(stock)
  })

  it('is cancelled when nobody knows the product', () => {
    expect(statusOf(at(2000, order(1, { sku: 'CHAIR' })))).toEqual(['UNKNOWN_PRODUCT'])
  })

  it.each([
    ['payment-fails', 3000, 'PAYMENT_FAILED'],
    ['timeout', 30_000, 'TIMEOUT'],
  ] as const)('%s: gives its items back', (fate, when, reason) => {
    const one = order(2, { fate })
    const before = at(when - 1, one)
    expect(statusOf(before)).toEqual(['PENDING'])
    expect(before.stock.MAT?.reserved).toBe(2)
    const after = at(when, one)
    expect(statusOf(after)).toEqual([reason])
    expect(after.stock.MAT).toEqual({ stock: 3, reserved: 0 })
  })
})

describe('several orders', () => {
  it('the earlier one gets the last ones, in whatever order they lie there', () => {
    const early = order(2)
    const late = order(2, { after: 100 })
    expect(statusOf(at(10_000, late, early))).toEqual(['OUT_OF_STOCK', 'CONFIRMED'])
  })

  it('what one gives back, a later one can have; an earlier one can\'t', () => {
    const fails = order(3, { fate: 'payment-fails' }) // holds all three from 1.5 to 3 s
    expect(statusOf(at(60_000, fails, order(1, { after: 1000 })))).toEqual(['PAYMENT_FAILED', 'OUT_OF_STOCK']) // asked at 2.5 s
    expect(statusOf(at(60_000, fails, order(1, { after: 2000 })))).toEqual(['PAYMENT_FAILED', 'CONFIRMED']) // asked at 3.5 s
  })
})
