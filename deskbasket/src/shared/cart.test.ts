import { describe, expect, it } from 'vitest'
import { add, countAll, estimateInCents, fix, problemOf, remove, takeOne, MOST_LINES } from './cart'
import type { CartLine, Product } from './types'

const product = (sku: string, available: number, price = 10): Product => ({ sku, name: sku, price, stock: available + 2, reserved: 2, available })
const mat = product('SKU-10', 3, 24.99)
const mouse = product('SKU-2', 800, 29.99)
const plenty = product('SKU-99', 5000)

describe('adding', () => {
  it('starts a line, then raises it', () => {
    const once = add([], mat, 1)
    expect(once).toEqual({ lines: [{ sku: 'SKU-10', qty: 1 }], refusal: null })
    expect(add(once.lines, mat, 2)).toEqual({ lines: [{ sku: 'SKU-10', qty: 3 }], refusal: null })
  })

  it('stops at what there is, and changes nothing', () => {
    const all = [{ sku: 'SKU-10', qty: 3 }]
    expect(add(all, mat, 1)).toEqual({ lines: all, refusal: 'stock' })
    expect(add([], mat, 4)).toEqual({ lines: [], refusal: 'stock' })
    expect(add([], product('SKU-1', 0), 1).refusal).toBe('stock')
  })

  it('stops at 1000 of one item, however many there are', () => {
    expect(add([{ sku: 'SKU-99', qty: 999 }], plenty, 1).refusal).toBeNull()
    expect(add([{ sku: 'SKU-99', qty: 1000 }], plenty, 1).refusal).toBe('limit')
  })

  it('stops at 50 different items, but more of one that is there is fine', () => {
    const full: CartLine[] = Array.from({ length: MOST_LINES }, (_, n) => ({ sku: n === 0 ? 'SKU-2' : `X-${String(n)}`, qty: 1 }))
    expect(add(full, mat, 1).refusal).toBe('lines')
    expect(add(full, mouse, 1).refusal).toBeNull()
  })
})

it('takes one away, and the line with the last one', () => {
  expect(takeOne([{ sku: 'SKU-2', qty: 2 }], 'SKU-2')).toEqual([{ sku: 'SKU-2', qty: 1 }])
  expect(takeOne([{ sku: 'SKU-2', qty: 1 }, { sku: 'SKU-10', qty: 1 }], 'SKU-2')).toEqual([{ sku: 'SKU-10', qty: 1 }])
  expect(remove([{ sku: 'SKU-2', qty: 7 }], 'SKU-2')).toEqual([])
})

describe('when the stock changed under the cart', () => {
  const lines = [{ sku: 'SKU-10', qty: 5 }, { sku: 'SKU-2', qty: 1 }, { sku: 'SKU-1', qty: 2 }, { sku: 'SKU-77', qty: 1 }]
  const soldOut = product('SKU-1', 0)

  it('names what is wrong with a line', () => {
    const products = [mat, mouse, soldOut]
    expect(lines.map((line) => problemOf(line, products.find(({ sku }) => sku === line.sku)))).toEqual(['too-many', null, 'sold-out', 'gone'])
  })

  it('fixes the quantities, and leaves what is no longer sold to the visitor', () => {
    expect(fix(lines, [mat, mouse, soldOut])).toEqual([{ sku: 'SKU-10', qty: 3 }, { sku: 'SKU-2', qty: 1 }, { sku: 'SKU-77', qty: 1 }])
  })
})

it('counts and adds up', () => {
  const lines = [{ sku: 'SKU-10', qty: 3 }, { sku: 'SKU-2', qty: 2 }]
  expect(countAll(lines)).toBe(5)
  expect(estimateInCents(lines, [mat, mouse])).toBe(3 * 2499 + 2 * 2999)
  expect(estimateInCents([{ sku: 'SKU-77', qty: 1 }], [mat])).toBe(0) // no price known
})
