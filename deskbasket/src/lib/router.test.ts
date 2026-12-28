import { describe, expect, it } from 'vitest'
import { hrefOf, parseRoute, type Route } from './router'

describe('the shop\'s addresses', () => {
  const routes: Route[] = [
    { page: 'home', category: null },
    { page: 'home', category: 'storage-and-hubs' },
    { page: 'search', query: 'usb-c & more' },
    { page: 'product', sku: 'SKU-1' },
    { page: 'cart' },
    { page: 'checkout' },
    { page: 'orders' },
    { page: 'order', id: '0b9c5b1e-3c1f-4a43-9f6d-000000000001' },
    { page: 'not-found' },
  ]
  it.each(routes)('$page: the address leads back to the same page', (route) => {
    expect(parseRoute(hrefOf(route))).toEqual(route)
  })

  it.each(['', '#', '#/'])('%o is the home page', (hash) => {
    expect(parseRoute(hash)).toEqual({ page: 'home', category: null })
  })

  it.each(['#/nope', '#/p', '#/cart/2', '#/orders/1/2', '#/p/%E0%A4%A', '#/test-controls/x/y'])('%o is not a page', (hash) => {
    expect(parseRoute(hash)).toEqual({ page: 'not-found' })
  })

  it('takes a search without words', () => {
    expect(parseRoute('#/search')).toEqual({ page: 'search', query: '' })
    expect(parseRoute('#/search?q=')).toEqual({ page: 'search', query: '' })
  })
})
