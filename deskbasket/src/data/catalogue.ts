import { useEffect, useState, useSyncExternalStore } from 'react'
import type { Product } from '../shared/types'
import { asShopError, ShopError } from './errors'
import { source } from './index'

// The products, loaded once and shared by every page: the same number of desk mats on the card, the product's page and in
// the cart.
interface Catalogue {
  state: 'loading' | 'ready' | 'failed'
  products: Product[]
  away: boolean // nobody answered when the shop was asked for them last
}

let now: Catalogue = { state: 'loading', products: [], away: false }
const listeners = new Set<() => void>()

function set(next: Catalogue): void {
  now = next
  for (const listener of listeners) listener()
}

// No answer at all, or the gateway's word for it: the service behind it is gone (502, 503) or silent (504)
function nobodyAnswered(thrown: unknown): boolean {
  const { kind, httpStatus } = asShopError(thrown)
  return kind === 'network' || [502, 503, 504].includes(httpStatus ?? 0)
}

export async function loadProducts(): Promise<void> {
  try {
    const { items } = await source.listProducts()
    set({ state: 'ready', products: items, away: false })
  } catch (thrown) {
    const away = nobodyAnswered(thrown)
    set(now.state === 'ready' ? { ...now, away } : { state: 'failed', products: [], away }) // a list from a minute ago is better than none
  }
}

// For a page where the numbers matter: are they still right? A list that is on its way will be new enough
export function checkProducts(): void {
  if (now.state !== 'loading') void loadProducts()
}

export function loadProductsAgain(): void {
  set({ ...now, state: 'loading', products: [] })
  void loadProducts()
}

// Called once, before the first page
export function openCatalogue(): void {
  void loadProducts()
  source.watchProducts(() => void loadProducts())
}

export const useCatalogue = (): Catalogue =>
  useSyncExternalStore(
    (listener) => {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },
    () => now,
  )

export const useProductName = (sku: string): string | undefined => useCatalogue().products.find((each) => each.sku === sku)?.name

function putIn(product: Product): void {
  const others = now.products.some(({ sku }) => sku === product.sku)
  set({ ...now, products: others ? now.products.map((each) => (each.sku === product.sku ? product : each)) : [...now.products, product] })
}

export type OneProduct = { state: 'ready'; product: Product } | { state: 'loading' | 'failed' | 'not-found' }

// One product, for its own page: at once from the list, and asked for again, because its numbers may have changed since
export function useProduct(sku: string): OneProduct & { again: () => void } {
  const { products } = useCatalogue()
  const [attempt, setAttempt] = useState(1)
  const [trouble, setTrouble] = useState<{ of: string; state: 'failed' | 'not-found' } | null>(null)
  useEffect(() => {
    let wanted = true
    source.getProduct(sku).then(putIn, (error: unknown) => {
      const unknown = error instanceof ShopError && (error.kind === 'not-found' || error.kind === 'rejected') // 400: not even a possible SKU
      if (wanted) setTrouble({ of: sku, state: unknown ? 'not-found' : 'failed' })
    })
    return () => {
      wanted = false // the visitor went on to another product
    }
  }, [sku, attempt])

  const again = (): void => {
    setTrouble(null)
    setAttempt(attempt + 1)
  }
  const product = products.find((each) => each.sku === sku)
  if (product !== undefined) return { state: 'ready', product, again }
  return { state: trouble?.of === sku ? trouble.state : 'loading', again }
}
