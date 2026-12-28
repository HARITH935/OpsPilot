import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ShopError } from './errors'
import { liveSource } from './live/source'
import { setNextResult } from './pretend/controls'
import { pretendSource } from './pretend/source'
import { pretendBrowser } from '../../tools/pretendBrowser'
import * as storage from './storage'

beforeEach(() => {
  pretendBrowser()
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

describe('what the browser remembers', () => {
  const asNumber = (stored: unknown): number => (typeof stored === 'number' ? stored : 0)

  it('gives back what was written, and the same object while nothing changed', () => {
    const asList = (stored: unknown): unknown[] => (Array.isArray(stored) ? stored : [])
    storage.write('list', [1, 2])
    expect(storage.read('list', asList)).toEqual([1, 2])
    expect(storage.read('list', asList)).toBe(storage.read('list', asList))
  })

  it.each(['{"half":', '"three"', 'null'])('takes %s for nothing instead of failing', (text) => {
    pretendBrowser({ 'dbk.count': text })
    expect(storage.read('count', asNumber)).toBe(0)
  })

  it('throws away what an older version left, and only what is its own', () => {
    pretendBrowser({ 'dbk.version': '0', 'dbk.cart': '[1]', 'opspilot.theme': 'dark' })
    storage.openStorage()
    expect(Object.keys(localStorage).sort()).toEqual(['dbk.version', 'opspilot.theme'])
    pretendBrowser({ 'dbk.version': '1', 'dbk.cart': '[1]' })
    storage.openStorage()
    expect(localStorage.getItem('dbk.cart')).toBe('[1]')
  })

  it('keeps what OpsPilot wrote before the shop was ever opened', () => {
    pretendBrowser({ 'dbk.fault': '{"state":"active"}' })
    storage.openStorage()
    expect(Object.keys(localStorage).sort()).toEqual(['dbk.fault', 'dbk.version'])
  })
})

describe('the demo\'s products', () => {
  it('are the backend\'s ten: names, prices and first stock', async () => {
    const seed = readFileSync(join(import.meta.dirname, '../../../services/inventory-service/src/main/resources/db/migration/V2__seed_products.sql'), 'utf8')
    const backend = [...seed.matchAll(/\('(SKU-\d+)',\s*'([^']+)',\s*([\d.]+),\s*(\d+)\)/g)].map(([, sku, name, price, stock]) => ({
      sku, name, price: Number(price), stock: Number(stock), reserved: 0, available: Number(stock),
    }))
    expect(backend).toHaveLength(10)
    const { items, total } = await pretendSource.listProducts()
    expect(items).toEqual(backend)
    expect(total).toBe(10)
  })

  it('follow the stock that orders leave', async () => {
    let looks = 0
    const stop = pretendSource.watchProducts(() => looks++)
    storage.write('cart', []) // not about stock
    expect(looks).toBe(0)
    storage.write('pretend', { stock: { 'SKU-10': { stock: 3, reserved: 2 } } })
    expect(looks).toBe(1)
    stop()
    expect(await pretendSource.getProduct('SKU-10')).toMatchObject({ stock: 3, reserved: 2, available: 1 })
    expect(await pretendSource.getProduct('SKU-1')).toMatchObject({ stock: 500, available: 500 })
  })

  it('don\'t include one that isn\'t sold', async () => {
    await expect(pretendSource.getProduct('SKU-11')).rejects.toMatchObject({ kind: 'not-found', httpStatus: 404 })
  })
})

describe('the live shop\'s products', () => {
  const row = (sku: string) => ({ sku, name: sku, price: 1, stock: 5, reserved: 1, available: 4 })
  const answers = (...each: (() => Promise<Response>)[]) => {
    const fetch = vi.fn(() => (each.shift() ?? (() => Promise.reject(new TypeError('no more answers'))))())
    vi.stubGlobal('fetch', fetch)
    return fetch
  }
  const json = (body: unknown, status = 200, headers = {}) => () => Promise.resolve(new Response(JSON.stringify(body), { status, headers }))
  const down = () => Promise.reject(new TypeError('Failed to fetch'))
  const page = (...skus: string[]) => json({ content: skus.map(row), page: 0, size: 100, totalElements: skus.length, totalPages: 1 })

  it('come from /api in the order a person counts', async () => {
    const fetch = answers(page('SKU-1', 'SKU-10', 'SKU-2'))
    const { items, page: number, total } = await liveSource.listProducts()
    expect(items.map(({ sku }) => sku)).toEqual(['SKU-1', 'SKU-2', 'SKU-10'])
    expect([number, total]).toEqual([1, 3])
    expect(fetch).toHaveBeenCalledExactlyOnceWith('/api/products?page=0&size=100', expect.anything())
  })

  it('survive a short hiccup: three more tries, after 0.5, 1 and 2 seconds', async () => {
    vi.useFakeTimers()
    const fetch = answers(down, json({}, 503), json({}, 429, { 'Retry-After': '1' }), page('SKU-1'))
    const asked = liveSource.listProducts()
    await vi.advanceTimersByTimeAsync(499)
    expect(fetch).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(1)
    expect(fetch).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(3000)
    expect((await asked).items).toHaveLength(1)
  })

  it('give up after that, and say what kind of trouble it was', async () => {
    vi.useFakeTimers()
    const fetch = answers(down, down, down, down)
    const asked = expect(liveSource.listProducts()).rejects.toMatchObject({ kind: 'network', httpStatus: null })
    await vi.advanceTimersByTimeAsync(4000)
    await asked
    expect(fetch).toHaveBeenCalledTimes(4)
  })

  it.each([
    [400, 'rejected'],
    [404, 'not-found'],
    [418, 'unexpected'],
  ])('don\'t ask twice after a %i', async (status, kind) => {
    const fetch = answers(json({}, status))
    await expect(liveSource.getProduct('SKU 1')).rejects.toMatchObject({ kind, httpStatus: status })
    expect(fetch).toHaveBeenCalledExactlyOnceWith('/api/products/SKU%201', expect.anything())
  })

  it('refuse an answer of another shape', async () => {
    answers(json({ products: [] }))
    await expect(liveSource.listProducts()).rejects.toBeInstanceOf(ShopError)
    answers(json({ sku: 'SKU-1', name: 'Keyboard' }))
    await expect(liveSource.getProduct('SKU-1')).rejects.toMatchObject({ kind: 'unexpected' })
  })
})

describe('the live shop\'s orders', () => {
  const input = { customerId: 'guest-abc', items: [{ sku: 'SKU-1', qty: 2 }] }
  const answerWith = (status: number, body: unknown, headers = {}) => {
    const fetch = vi.fn<typeof globalThis.fetch>(() => Promise.resolve(new Response(JSON.stringify(body), { status, headers })))
    vi.stubGlobal('fetch', fetch)
    return fetch
  }

  it('are sent with their key, and without the login of anybody who uses OpsPilot in the same browser', async () => {
    const fetch = answerWith(202, { orderId: 'a1', status: 'PENDING' })
    expect(await liveSource.createOrder(input, 'key-1')).toEqual({ orderId: 'a1' })
    const [address, request] = fetch.mock.calls[0] ?? []
    expect(address).toBe('/api/orders')
    expect(request).toMatchObject({ method: 'POST', credentials: 'omit', headers: { 'Idempotency-Key': 'key-1' }, body: JSON.stringify(input) })
  })

  it.each([
    [400, 'rejected'],
    [404, 'not-found'],
    [429, 'rate-limited'],
    [500, 'server'],
    [503, 'server'],
    [403, 'unexpected'],
  ])('are sent once: a %i is told, not tried again behind the customer\'s back', async (status, kind) => {
    const fetch = answerWith(status, {}, { 'Retry-After': '7' })
    await expect(liveSource.createOrder(input, 'key-1')).rejects.toMatchObject({ kind, httpStatus: status, retryAfterSeconds: 7 })
    await expect(liveSource.getOrder('a1')).rejects.toMatchObject({ kind, httpStatus: status })
    expect(fetch).toHaveBeenCalledTimes(2)
  })

  it('that vanish on the way are told apart: no network here, or no answer there', async () => {
    vi.stubGlobal('fetch', vi.fn(() => Promise.reject(new TypeError('Failed to fetch'))))
    await expect(liveSource.createOrder(input, 'key-1')).rejects.toMatchObject({ kind: 'network', code: 'NETWORK' })
    vi.stubGlobal('navigator', { onLine: false })
    await expect(liveSource.createOrder(input, 'key-1')).rejects.toMatchObject({ kind: 'network', code: 'OFFLINE' })
  })

  it('need a number: a yes without one is no yes', async () => {
    answerWith(202, { status: 'PENDING' })
    await expect(liveSource.createOrder(input, 'key-1')).rejects.toMatchObject({ kind: 'unexpected' })
    answerWith(200, { id: 'a1', status: 'SHIPPED' })
    await expect(liveSource.getOrder('a1')).rejects.toMatchObject({ kind: 'unexpected' })
  })
})

describe('the demo\'s orders', () => {
  const START = Date.parse('2026-12-28T10:00:00.000Z')
  const mats = (qty: number) => ({ customerId: 'guest-abc', items: [{ sku: 'SKU-10', qty }] })
  const settle = async <T>(work: Promise<T>): Promise<T> => {
    await vi.advanceTimersByTimeAsync(450) // the shop's answer and the lock
    return work
  }
  const matsLeft = async () => (await pretendSource.getProduct('SKU-10')).available
  beforeEach(() => {
    vi.useFakeTimers({ now: START })
  })

  it('go through by themselves and take their items', async () => {
    const { orderId } = await settle(pretendSource.createOrder(mats(2), 'key-1'))
    expect(await pretendSource.getOrder(orderId)).toMatchObject({ status: 'PENDING', progress: 1, totalAmount: null })
    expect(await matsLeft()).toBe(3)
    await vi.advanceTimersByTimeAsync(1500)
    expect(await pretendSource.getOrder(orderId)).toMatchObject({ status: 'PENDING', progress: 2, totalAmount: 49.98 })
    expect(await matsLeft()).toBe(1)
    await vi.advanceTimersByTimeAsync(3000)
    expect(await pretendSource.getOrder(orderId)).toMatchObject({ status: 'CONFIRMED', progress: 4 })
    expect(await pretendSource.getProduct('SKU-10')).toMatchObject({ stock: 1, reserved: 0, available: 1 })
  })

  it('are all confirmed, twenty in a row, while nothing is wrong', async () => {
    const ids = new Set<string>()
    for (let count = 1; count <= 20; count += 1) {
      const { orderId } = await settle(pretendSource.createOrder({ customerId: 'guest-abc', items: [{ sku: 'SKU-1', qty: 1 }] }, `key-${String(count)}`))
      ids.add(orderId)
    }
    await vi.advanceTimersByTimeAsync(10_000)
    const orders = await Promise.all([...ids].map((id) => pretendSource.getOrder(id)))
    expect(orders.filter(({ status }) => status === 'CONFIRMED')).toHaveLength(20)
  })

  it('show nothing that a customer has no business to know', async () => {
    const { orderId } = await settle(pretendSource.createOrder(mats(1), 'key-1'))
    expect(await pretendSource.getOrder(orderId)).not.toHaveProperty('fate')
    expect(await pretendSource.getOrder(orderId)).not.toHaveProperty('idempotencyKey')
  })

  it('with the same key are the same order', async () => {
    const first = await settle(pretendSource.createOrder(mats(1), 'key-1'))
    const again = await settle(pretendSource.createOrder(mats(1), 'key-1'))
    const other = await settle(pretendSource.createOrder(mats(1), 'key-2'))
    expect(again).toEqual(first)
    expect(other).not.toEqual(first)
  })

  it('tell the shelves at every step, though nobody writes anything down', async () => {
    const seen: number[] = []
    const stop = pretendSource.watchProducts(() => void matsLeft().then((left) => seen.push(left)))
    await settle(pretendSource.createOrder(mats(2), 'key-1'))
    await vi.advanceTimersByTimeAsync(10_000)
    expect(seen).toEqual([3, 1, 1, 1]) // placed, reserved, paid, confirmed
    stop()
    expect(vi.getTimerCount()).toBe(0)
  })

  it('that nobody has are said not to exist', async () => {
    await expect(pretendSource.getOrder('nobodys')).rejects.toMatchObject({ kind: 'not-found', httpStatus: 404 })
  })

  it('go wrong when the test page asks for it, once', async () => {
    setNextResult('server-error')
    const refused = expect(pretendSource.createOrder(mats(1), 'key-1')).rejects.toMatchObject({ kind: 'server', httpStatus: 500, code: 'ORDER_SERVICE_ERROR' })
    await settle(refused)
    setNextResult('payment-fails')
    const fails = await settle(pretendSource.createOrder(mats(1), 'key-1'))
    const works = await settle(pretendSource.createOrder(mats(1), 'key-2'))
    await vi.advanceTimersByTimeAsync(10_000)
    expect(await pretendSource.getOrder(fails.orderId)).toMatchObject({ status: 'CANCELLED', cancelReason: 'PAYMENT_FAILED' })
    expect(await pretendSource.getOrder(works.orderId)).toMatchObject({ status: 'CONFIRMED' })
  })

  describe('while the bad release is out', () => {
    const minutes = (count: number) => new Date(Date.now() + count * 60_000).toISOString()
    const release = (faultId: string) => { storage.write('fault', { state: 'active', faultId, startedAt: minutes(0), expiresAt: minutes(5) }) }
    // Which of the next ones fail. SKU-1: there are 500 of it
    const failures = async (count: number): Promise<number[]> => {
      const failed: number[] = []
      for (let call = 1; call <= count; call += 1) {
        const made = pretendSource.createOrder({ customerId: 'guest', items: [{ sku: 'SKU-1', qty: 1 }] }, String(Date.now())).then(
          () => { /* a normal order */ },
          (error: unknown) => {
            expect(error).toMatchObject({ kind: 'server', httpStatus: 500, code: 'ORDER_SERVICE_ERROR' })
            failed.push(call)
          },
        )
        await settle(made)
      }
      return failed
    }

    it('fail three times in ten, the first one among them', async () => {
      expect(await failures(20)).toEqual([])
      release('f1')
      expect(await failures(20)).toEqual([1, 5, 8, 11, 15, 18])
    })

    it('are counted from the start again when it comes a second time', async () => {
      release('f1')
      expect(await failures(3)).toEqual([1])
      release('f2')
      expect(await failures(3)).toEqual([1])
    })

    it('that failed are never made, and those made before it go on', async () => {
      const { orderId } = await settle(pretendSource.createOrder(mats(1), 'key-1'))
      release('f1')
      await failures(1)
      await vi.advanceTimersByTimeAsync(10_000)
      expect(await pretendSource.getOrder(orderId)).toMatchObject({ status: 'CONFIRMED' })
      expect((JSON.parse(localStorage.getItem('dbk.pretend') ?? '{}') as { orders: unknown[] }).orders).toHaveLength(1)
    })

    it('are fine again when OpsPilot says so, and also when it says nothing for five minutes', async () => {
      release('f1')
      storage.write('fault', { state: 'none', since: minutes(0) })
      expect(await failures(10)).toEqual([])
      release('f2')
      await vi.advanceTimersByTimeAsync(5 * 60_000)
      expect(await failures(10)).toEqual([])
    })
  })

  it('are all gone after a reset, and the shelves are full again', async () => {
    const { orderId } = await settle(pretendSource.createOrder(mats(2), 'key-1'))
    await vi.advanceTimersByTimeAsync(10_000)
    expect(await matsLeft()).toBe(1)
    pretendSource.resetLocal()
    expect(await matsLeft()).toBe(3)
    await expect(pretendSource.getOrder(orderId)).rejects.toBeInstanceOf(ShopError)
    expect(Object.keys(localStorage)).toEqual(['dbk.version'])
  })
})
