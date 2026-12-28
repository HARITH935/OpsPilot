import { toCents } from '../lib/money'
import type { CartLine, Product } from './types'

// The cart's rules, without a page or a browser. The backend has the same limits, and it has the last word
export const MOST_OF_ONE = 1000
export const MOST_LINES = 50

export const REFUSALS = {
  stock: "That's all we have right now.",
  limit: 'You can order up to 1000 of one item.',
  lines: 'You can order up to 50 different items at once.',
}
export type Refusal = keyof typeof REFUSALS

export const mostOf = (product: Product): number => Math.min(MOST_OF_ONE, product.available)
export const countOf = (lines: CartLine[], sku: string): number => lines.find((line) => line.sku === sku)?.qty ?? 0
export const countAll = (lines: CartLine[]): number => lines.reduce((sum, line) => sum + line.qty, 0)

// Why this many more of a product can't go in the cart, or null if they can
export function refusalOf(lines: CartLine[], product: Product, qty: number): Refusal | null {
  const wanted = countOf(lines, product.sku) + qty
  if (wanted > MOST_OF_ONE) return 'limit'
  if (wanted > product.available) return 'stock'
  return wanted === qty && lines.length >= MOST_LINES ? 'lines' : null
}

// All or nothing: a visitor who asks for 5 never gets 3
export function add(lines: CartLine[], product: Product, qty: number): { lines: CartLine[]; refusal: Refusal | null } {
  const refusal = refusalOf(lines, product, qty)
  if (refusal !== null) return { lines, refusal }
  const isIn = countOf(lines, product.sku) > 0
  return { lines: isIn ? lines.map((line) => (line.sku === product.sku ? { ...line, qty: line.qty + qty } : line)) : [...lines, { sku: product.sku, qty }], refusal }
}

export const remove = (lines: CartLine[], sku: string): CartLine[] => lines.filter((line) => line.sku !== sku)

// One less; at 1 the line goes
export const takeOne = (lines: CartLine[], sku: string): CartLine[] =>
  lines.map((line) => (line.sku === sku ? { ...line, qty: line.qty - 1 } : line)).filter((line) => line.qty > 0)

// While something lies in the cart, others buy too. gone: the shop doesn't sell it any more
export type LineProblem = 'gone' | 'sold-out' | 'too-many'
export function problemOf(line: CartLine, product: Product | undefined): LineProblem | null {
  if (product === undefined) return 'gone'
  if (product.available === 0) return 'sold-out'
  return line.qty > mostOf(product) ? 'too-many' : null
}

// "Fix quantities": down to what there is. What isn't sold any more stays until the visitor removes it: they should notice
export function fix(lines: CartLine[], products: Product[]): CartLine[] {
  return lines.flatMap((line) => {
    const product = products.find(({ sku }) => sku === line.sku)
    if (product === undefined) return [line]
    const qty = Math.min(line.qty, mostOf(product))
    return qty > 0 ? [{ ...line, qty }] : []
  })
}

// An estimate: the backend prices the order when it is placed
export const estimateInCents = (lines: CartLine[], products: Product[]): number =>
  lines.reduce((sum, line) => sum + line.qty * toCents(products.find(({ sku }) => sku === line.sku)?.price ?? 0), 0)
