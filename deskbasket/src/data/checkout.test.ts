import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { pretendBrowser } from '../../tools/pretendBrowser'
import type { CreateOrderInput, CreateOrderResult } from '../shared/types'

// Placing an order: how often is it sent, with which key, and what is left in the cart?
let sent: { input: CreateOrderInput; key: string }[]
let answer: () => Promise<CreateOrderResult>
let page: Awaited<ReturnType<typeof open>>
const accepted = vi.fn()

async function open() {
  vi.resetModules()
  const [{ source }, errors, cart, checkout, orders, storage] = await Promise.all([
    import('./index'), import('./errors'), import('./cart'), import('./checkout'), import('./myOrders'), import('./storage'),
  ])
  vi.spyOn(source, 'createOrder').mockImplementation((input, key) => {
    sent.push({ input, key })
    return answer()
  })
  return { ...errors, ...cart, ...checkout, ...orders, ...storage }
}

const keys = () => sent.map(({ key }) => key)
const place = async () => {
  const placing = page.placeOrder(accepted)
  await vi.advanceTimersByTimeAsync(100)
  await placing
}
const failWith = (kind: 'server' | 'rejected' | 'rate-limited' | 'network', details = {}) => () => Promise.reject(new page.ShopError(kind, details))
const putInCart = (sku: string, qty: number) => { page.write('cart', [{ sku, qty }]) }

beforeEach(async () => {
  vi.useFakeTimers({ now: Date.parse('2026-12-28T10:00:00.000Z') })
  pretendBrowser()
  accepted.mockClear()
  sent = []
  answer = () => Promise.resolve({ orderId: 'a1' })
  page = await open()
  putInCart('SKU-1', 2)
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('an order the shop takes', () => {
  it('is remembered, and the cart is empty', async () => {
    await place()
    expect(sent).toEqual([{ input: { customerId: expect.stringMatching(/^guest-[a-z0-9]{12}$/) as string, items: [{ sku: 'SKU-1', qty: 2 }] }, key: expect.stringMatching(/^[a-z0-9]{32}$/) as string }])
    expect(accepted).toHaveBeenCalledExactlyOnceWith('a1')
    expect(page.myOrdersNow().map(({ order }) => [order.id, order.status, order.items])).toEqual([['a1', 'PENDING', [{ sku: 'SKU-1', qty: 2 }]]])
    expect(page.cartNow()).toEqual([])
    expect(localStorage.getItem('dbk.checkout')).toBeNull()
  })

  it('is told to the page while the cart is still full', async () => {
    accepted.mockImplementationOnce(() => { expect(page.cartNow()).toHaveLength(1) })
    await place()
    expect(accepted).toHaveBeenCalledOnce()
  })

  it('is sent once, however fast somebody taps', async () => {
    void page.placeOrder(accepted)
    void page.placeOrder(accepted)
    await place()
    await vi.advanceTimersByTimeAsync(100)
    expect(sent).toHaveLength(1)
    expect(accepted).toHaveBeenCalledOnce()
  })

  it('leaves alone what was put in the cart meanwhile', async () => {
    answer = () => {
      putInCart('SKU-3', 1)
      return Promise.resolve({ orderId: 'a1' })
    }
    await place()
    expect(page.cartNow()).toEqual([{ sku: 'SKU-3', qty: 1 }])
  })

  it('belongs to the same made-up customer as the one before', async () => {
    await place()
    putInCart('SKU-2', 1)
    await place()
    expect(sent[0]?.input.customerId).toBe(sent[1]?.input.customerId)
    expect(new Set(keys()).size).toBe(2)
  })
})

describe('an order that didn\'t get through', () => {
  beforeEach(async () => {
    answer = failWith('server', { httpStatus: 500 })
    await place()
  })

  it('leaves the cart full and nothing in the list of orders', () => {
    expect(page.cartNow()).toEqual([{ sku: 'SKU-1', qty: 2 }])
    expect(page.myOrdersNow()).toEqual([])
    expect(accepted).not.toHaveBeenCalled()
  })

  it('is sent again with the same key', async () => {
    await place()
    await place()
    expect(new Set(keys()).size).toBe(1)
  })

  it('also after a reload', async () => {
    page = await open()
    await place()
    expect(sent).toHaveLength(2)
    expect(new Set(keys()).size).toBe(1)
  })

  it('is another order, with another key, when the cart has changed', async () => {
    putInCart('SKU-1', 3)
    await place()
    expect(new Set(keys()).size).toBe(2)
  })

  it('and the same one when only the lines changed places', async () => {
    page.write('cart', [{ sku: 'SKU-1', qty: 1 }, { sku: 'SKU-2', qty: 1 }])
    await place()
    page.write('cart', [{ sku: 'SKU-2', qty: 1 }, { sku: 'SKU-1', qty: 1 }])
    await place()
    expect(keys()[1]).toBe(keys()[2])
  })
})

describe('what OpsPilot is told', () => {
  const told = () => (JSON.parse(localStorage.getItem('dbk.events') ?? '[]') as { type: string; id: string; payload: object }[])

  it('of an order the shop takes: that it was placed', async () => {
    await place()
    expect(told()).toEqual([
      { v: 1, id: 'a1:order-placed', type: 'order-placed', payload: { mode: 'demo', occurredAt: '2026-12-28T10:00:00.000Z', orderId: 'a1', items: [{ sku: 'SKU-1', qty: 2 }] } },
    ])
  })

  it('of one that fails: every try', async () => {
    answer = failWith('server', { httpStatus: 500, code: 'ORDER_SERVICE_ERROR' })
    await place()
    await place()
    expect(told().map(({ type }) => type)).toEqual(['order-failed', 'order-failed'])
    expect(told()[0]?.payload).toMatchObject({ mode: 'demo', httpStatus: 500, errorCode: 'ORDER_SERVICE_ERROR', itemCount: 2 })
    expect(new Set(told().map(({ id }) => id)).size).toBe(2)
  })

  it.each([
    ['the shop refuses', 'rejected', {}],
    ['came too soon after others', 'rate-limited', {}],
    ['never left this device', 'network', { code: 'OFFLINE' }],
  ] as const)('of one that %s: nothing', async (_, kind, details) => {
    answer = failWith(kind, details)
    await place()
    expect(told()).toEqual([])
  })
})

it('an order the shop refuses is never sent again under the same key', async () => {
  answer = failWith('rejected', { httpStatus: 400 })
  await place()
  await place()
  expect(new Set(keys()).size).toBe(2)
  expect(page.cartNow()).toHaveLength(1)
})
