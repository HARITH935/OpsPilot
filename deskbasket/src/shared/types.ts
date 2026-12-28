// The contract between the pages, the shop's data and (later) OpsPilot. Each phase adds its part.

// ---------- the mode ----------
export type ShopMode = 'live' | 'demo' // VITE_DESKBASKET_MODE, fixed when the site is built

// ---------- what the backend sends ----------
export interface Product {
  sku: string // 'SKU-1' … 'SKU-10'
  name: string
  price: number // dollars, e.g. 89.99. Sums are made in cents (lib/money.ts)
  stock: number
  reserved: number // held by orders that aren't finished
  available: number // stock - reserved: what can still be ordered
}

export interface Page<T> {
  items: T[]
  page: number // starts at 1
  pageSize: number // up to 100
  total: number
}

// ---------- what only this browser knows ----------
export interface CartLine {
  sku: string
  qty: number
}

// ---------- where pages get data ----------
export type ApiErrorKind =
  | 'network' // no answer: offline, unreachable, or nothing for 10 seconds
  | 'server' // 500, 503 or another 5xx
  | 'rejected' // 400
  | 'not-found' // 404
  | 'rate-limited' // 429
  | 'unexpected' // any other answer, or one that isn't what was agreed

export interface ApiError {
  kind: ApiErrorKind
  httpStatus: number | null // null: there was no answer
  code: string
  message: string
  retryAfterSeconds: number | null
}

// The pages know only this, never which mode they run in. Every method rejects with an ApiError.
export interface ShopDataSource {
  readonly mode: ShopMode
  listProducts(params?: { page?: number; pageSize?: number }): Promise<Page<Product>>
  getProduct(sku: string): Promise<Product>
  // Calls `look` whenever the numbers may have changed; gives back how to stop that
  watchProducts(look: () => void): () => void
}
