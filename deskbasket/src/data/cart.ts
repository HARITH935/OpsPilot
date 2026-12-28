import { add, countOf, fix, mostOf, remove, takeOne, type Refusal } from '../shared/cart'
import type { CartLine, OrderItem, Product } from '../shared/types'
import { isItem } from '../shared/guards'
import { read, useStored, write } from './storage'

// The visitor's cart, in this browser. The rules are in shared/cart.ts; here it is only kept
const NAME = 'cart'

const asCart = (stored: unknown): CartLine[] => (Array.isArray(stored) ? stored.filter(isItem) : [])

export const cartNow = (): CartLine[] => read(NAME, asCart) // always what lies there now: another tab may have changed it

export const useCart = (): CartLine[] => useStored(NAME, asCart)

export function addToCart(product: Product, qty = 1): Refusal | null {
  const result = add(cartNow(), product, qty)
  if (result.refusal === null) write(NAME, result.lines)
  return result.refusal
}

export const takeOneFromCart = (sku: string): void => {
  write(NAME, takeOne(cartNow(), sku))
}
export const removeFromCart = (sku: string): void => {
  write(NAME, remove(cartNow(), sku))
}
export const fixCart = (products: Product[]): void => {
  write(NAME, fix(cartNow(), products))
}
export const emptyCart = (): void => {
  write(NAME, [])
}

// The items of an order that came to nothing, back beside whatever is in the cart now: as many of each as there still are.
// True if that is all of them
export function putBack(items: OrderItem[], products: Product[]): boolean {
  let all = true
  for (const { sku, qty } of items) {
    const product = products.find((each) => each.sku === sku)
    const room = product === undefined ? 0 : mostOf(product) - countOf(cartNow(), sku)
    const fits = Math.max(0, Math.min(qty, room))
    if (product !== undefined && fits > 0) addToCart(product, fits)
    if (fits < qty) all = false
  }
  return all
}
