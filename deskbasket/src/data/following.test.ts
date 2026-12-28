import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Order } from '../shared/types'
import { pretendBrowser } from '../../tools/pretendBrowser'

// How an order is followed, with a clock that is turned by hand and a shop that answers what each test wants. These tests
// run as the demo, whose shop also says how far an order is
const START = Date.parse('2026-12-28T10:00:00.000Z')
const pending: Order = { id: 'a1', status: 'PENDING', totalAmount: null, cancelReason: null, items: [{ sku: 'SKU-1', qty: 1 }], createdAt: '2026-12-28T10:00:00.000Z', updatedAt: '2026-12-28T10:00:00.000Z', progress: 1, stepTimes: { 1: '2026-12-28T10:00:00.000Z' } }
const confirmed: Order = { ...pending, status: 'CONFIRMED', totalAmount: 89.99, updatedAt: '2026-12-28T10:00:04.500Z', progress: 4 }
const down = (): Promise<Order> => Promise.reject(new page.ShopError('server', { httpStatus: 503 }))
const missing = (): Promise<Order> => Promise.reject(new page.ShopError('not-found', { httpStatus: 404 }))
const tooMany = (retryAfterSeconds: number | null) => (): Promise<Order> => Promise.reject(new page.ShopError('rate-limited', { httpStatus: 429, retryAfterSeconds }))

let answer: () => Promise<Order>
let asked: number[] // when, in ms after the order was placed
let page: Awaited<ReturnType<typeof open>>

// Every test gets modules of its own: like a page that has just been loaded
async function open() {
  vi.resetModules()
  const [{ source }, errors, orders, following] = await Promise.all([import('./index'), import('./errors'), import('./myOrders'), import('./following')])
  vi.spyOn(source, 'getOrder').mockImplementation(() => {
    asked.push(Date.now() - START)
    return answer()
  })
  return { ...errors, ...orders, ...following }
}

const pass = (ms: number) => vi.advanceTimersByTimeAsync(ms)
const mine = () => page.myOrdersNow().map(({ order }) => order.status)

beforeEach(async () => {
  vi.useFakeTimers({ now: START })
  pretendBrowser()
  asked = []
  answer = () => Promise.resolve(pending)
  page = await open()
  page.openOrders()
  const remembered = page.rememberOrder('a1', pending.items)
  await pass(50) // the lock
  await remembered
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('an order that was just placed', () => {
  it('is known before the shop is asked, with what was ordered and its first step', () => {
    expect(page.myOrdersNow()).toEqual([{ acceptedAt: '2026-12-28T10:00:00.000Z', order: pending }])
  })

  it('is asked about once a second, until it is confirmed', async () => {
    await pass(3000)
    expect(asked).toEqual([0, 1000, 2000, 3000])
    answer = () => Promise.resolve(confirmed)
    await pass(1100)
    expect(mine()).toEqual(['CONFIRMED'])
    await pass(60_000)
    expect(asked).toHaveLength(5)
  })

  it('is slow, not failed, when it takes longer than a minute', async () => {
    await pass(59_900)
    expect(page.followingNow('a1').state).toBe('following')
    await pass(200)
    expect(page.followingNow('a1').state).toBe('slow')
    expect(mine()).toEqual(['PENDING'])
    const { length } = asked
    expect(asked.at(-1)).toBe(60_000)
    await pass(60_000)
    expect(asked).toHaveLength(length)
  })

  it('never has two questions on their way', async () => {
    let done = (): void => undefined
    answer = () => new Promise((resolve) => { done = () => { resolve(pending) } })
    await pass(1000)
    expect(asked).toEqual([0, 1000])
    await pass(8000)
    expect(asked).toHaveLength(2)
    done()
    await pass(1000)
    expect(asked).toEqual([0, 1000, 10_050])
  })
})

describe('questions that fail', () => {
  it('change nothing about the order, and are asked a little slower from the third on', async () => {
    answer = down
    await pass(7000)
    expect(asked).toEqual([0, 1000, 2000, 3000, 5000, 7000]) // the first one was answered
    expect(page.followingNow('a1')).toMatchObject({ state: 'following', failedInRow: 5 })
    expect(mine()).toEqual(['PENDING'])
    answer = () => Promise.resolve(pending)
    await pass(2000)
    expect(page.followingNow('a1').failedInRow).toBe(0)
  })

  it('for a whole minute: the shop has lost touch, the order hasn\'t failed', async () => {
    answer = down
    await pass(61_000)
    expect(page.followingNow('a1').state).toBe('lost-touch')
    expect(mine()).toEqual(['PENDING'])
  })

  it('three in ten of them don\'t keep an order from being seen confirmed', async () => {
    let count = 0
    answer = () => {
      count += 1
      return [1, 4, 8].includes(count % 10) ? down() : Promise.resolve(count > 5 ? confirmed : pending)
    }
    await pass(10_000)
    expect(mine()).toEqual(['CONFIRMED'])
  })

  it('"too many requests" is no failure: it waits as long as it is told, 10 seconds at most, 3 if not told', async () => {
    answer = tooMany(2)
    await pass(3000)
    expect(asked).toEqual([0, 1000, 3000])
    answer = tooMany(null)
    await pass(5000)
    expect(asked.slice(3)).toEqual([5000, 8000])
    answer = tooMany(600)
    await pass(13_000)
    expect(asked.slice(5)).toEqual([11_000, 21_000])
    expect(page.followingNow('a1')).toMatchObject({ state: 'following', failedInRow: 0 })
  })
})

describe('an order the shop doesn\'t know', () => {
  it('may be too new to be read: that is no news for five seconds', async () => {
    answer = missing
    await pass(4000)
    expect(page.followingNow('a1').state).toBe('following')
    answer = () => Promise.resolve(confirmed)
    await pass(1100)
    expect(mine()).toEqual(['CONFIRMED'])
  })

  it('and after that it can\'t be found', async () => {
    answer = missing
    await pass(5000)
    expect(page.followingNow('a1').state).toBe('not-found')
    await pass(60_000)
    expect(asked.at(-1)).toBe(5000)
  })
})

describe('what OpsPilot is told about how it ended', () => {
  const told = () => (JSON.parse(localStorage.getItem('dbk.events') ?? '[]') as { type: string; payload: object }[]).filter(({ type }) => type !== 'order-placed')

  it('is nothing while questions fail', async () => {
    answer = down
    await pass(61_000)
    expect(told()).toEqual([])
  })

  it('is that it was confirmed, once, with the shop\'s own time and total, also when two tabs follow it', async () => {
    const otherTab = await open()
    otherTab.openOrders()
    answer = () => Promise.resolve(confirmed)
    await pass(5000)
    expect(told()).toEqual([
      { v: 1, id: 'a1:order-confirmed', type: 'order-confirmed', payload: { mode: 'demo', occurredAt: '2026-12-28T10:00:04.500Z', orderId: 'a1', totalAmount: 89.99 } },
    ])
  })

  it('is why it was cancelled', async () => {
    answer = () => Promise.resolve({ ...pending, status: 'CANCELLED', cancelReason: 'PAYMENT_FAILED' })
    await pass(1100)
    expect(told()).toMatchObject([{ type: 'order-cancelled', payload: { orderId: 'a1', reason: 'PAYMENT_FAILED' } }])
  })

  it('comes later when the shop was closed meanwhile', async () => {
    await pass(3_600_000)
    expect(told()).toEqual([])
    page = await open()
    answer = () => Promise.resolve(confirmed)
    page.openOrders()
    await pass(1000)
    expect(told()).toMatchObject([{ type: 'order-confirmed', payload: { occurredAt: '2026-12-28T10:00:04.500Z' } }])
  })
})

describe('coming back', () => {
  it('to the tab: asks at once', async () => {
    await pass(400)
    document.dispatchEvent(new Event('visibilitychange'))
    await pass(0)
    expect(asked).toEqual([0, 450])
  })

  it('after a reload: goes on until the same minute is over', async () => {
    await pass(40_000)
    page = await open()
    asked = []
    page.openOrders()
    await pass(19_900)
    expect(page.followingNow('a1').state).toBe('following')
    await pass(200)
    expect(page.followingNow('a1').state).toBe('slow')
    expect(asked.at(-1)).toBe(60_000)
  })

  it('after an hour: one question is enough', async () => {
    await pass(3_600_000)
    page = await open()
    asked = []
    answer = () => Promise.resolve(confirmed)
    page.openOrders()
    await pass(100)
    expect(asked).toHaveLength(1)
    expect(mine()).toEqual(['CONFIRMED'])
  })

  it('to many unfinished orders: two questions at a time', async () => {
    await pass(120_000)
    for (let number = 1; number <= 9; number++) {
      void page.rememberOrder(`b${String(number)}`, pending.items)
    }
    await pass(600)
    await pass(120_000)
    page = await open()
    asked = []
    let most = 0
    let underWay = 0
    answer = () => {
      underWay += 1
      most = Math.max(most, underWay)
      return new Promise((resolve) => setTimeout(() => { underWay -= 1; resolve(confirmed) }, 100))
    }
    page.openOrders()
    await pass(5000)
    expect(asked).toHaveLength(10)
    expect(most).toBe(2)
  })
})
