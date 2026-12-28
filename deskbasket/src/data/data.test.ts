import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ShopError } from './errors'
import { liveSource } from './live/source'
import { pretendSource } from './pretend/source'
import * as storage from './storage'

// A browser's storage and window, as far as these modules use them
function pretendBrowser(entries: Record<string, string> = {}): void {
  const kept = new Map(Object.entries(entries))
  vi.stubGlobal('window', new EventTarget())
  vi.stubGlobal(
    'localStorage',
    new Proxy({} as Storage, {
      get: (_, name) =>
        ({
          getItem: (key: string) => kept.get(key) ?? null,
          setItem: (key: string, value: string) => kept.set(key, value),
          removeItem: (key: string) => kept.delete(key),
        })[name as string],
      ownKeys: () => [...kept.keys()],
      getOwnPropertyDescriptor: (_, key) => (kept.has(key as string) ? { enumerable: true, configurable: true, value: kept.get(key as string) } : undefined),
    }),
  )
}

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
    storage.write('stock', { 'SKU-10': { stock: 3, reserved: 2 } })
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
