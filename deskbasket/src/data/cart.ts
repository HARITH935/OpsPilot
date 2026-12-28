import { add, fix, remove, takeOne, type Refusal } from '../shared/cart'
import type { CartLine, Product } from '../shared/types'
import { isRecord, read, useStored, write } from './storage'

// The visitor's cart, in this browser. The rules are in shared/cart.ts; here it is only kept
const NAME = 'cart'

const asCart = (stored: unknown): CartLine[] =>
  Array.isArray(stored) ? stored.filter((line): line is CartLine => isRecord(line) && typeof line.sku === 'string' && Number.isInteger(line.qty) && Number(line.qty) > 0) : []

const lines = (): CartLine[] => read(NAME, asCart) // always what lies there now: another tab may have changed it

export const useCart = (): CartLine[] => useStored(NAME, asCart)

export function addToCart(product: Product, qty = 1): Refusal | null {
  const result = add(lines(), product, qty)
  if (result.refusal === null) write(NAME, result.lines)
  return result.refusal
}

export const takeOneFromCart = (sku: string): void => {
  write(NAME, takeOne(lines(), sku))
}
export const removeFromCart = (sku: string): void => {
  write(NAME, remove(lines(), sku))
}
export const fixCart = (products: Product[]): void => {
  write(NAME, fix(lines(), products))
}
