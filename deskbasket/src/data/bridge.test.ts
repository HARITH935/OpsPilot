import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { pretendBrowser } from '../../tools/pretendBrowser'
import { asEvents, EVENTS } from '../shared/bridge'
import { addEvent } from './bridge'
import { liveSource } from './live/source'
import { read, write } from './storage'

// What the shop writes down for OpsPilot
const AT = '2026-12-28T10:00:00.000Z'
const written = () => read(EVENTS, asEvents).map(({ id }) => id)
const place = (orderId: string) => { addEvent('order-placed', orderId, AT, { orderId, items: [{ sku: 'SKU-1', qty: 1 }] }) }

beforeEach(() => { pretendBrowser() })
afterEach(() => { vi.unstubAllGlobals() })

it('the same news twice is one piece of news', () => {
  place('a1')
  place('a1') // another tab has seen it too
  addEvent('order-confirmed', 'a1', AT, { orderId: 'a1', totalAmount: 24.99 })
  expect(written()).toEqual(['a1:order-placed', 'a1:order-confirmed'])
})

it('the newest 200 are kept, the oldest of them first', () => {
  for (let order = 1; order <= 203; order += 1) place(`a${String(order)}`)
  expect(written()).toHaveLength(200)
  expect([written()[0], written().at(-1)]).toEqual(['a4:order-placed', 'a203:order-placed'])
})

it('the live shop forgets it together with "My orders", and keeps the cart', () => {
  write('myOrders', [])
  write('cart', [{ sku: 'SKU-1', qty: 1 }])
  place('a1')
  liveSource.resetLocal()
  expect(Object.keys(localStorage)).toEqual(['dbk.cart'])
})
