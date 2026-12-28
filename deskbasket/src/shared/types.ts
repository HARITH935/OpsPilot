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

export type OrderStatus = 'PENDING' | 'CONFIRMED' | 'CANCELLED'
export type CancelReason = 'OUT_OF_STOCK' | 'UNKNOWN_PRODUCT' | 'PAYMENT_FAILED' | 'TIMEOUT'

export interface OrderItem {
  sku: string
  qty: number // 1 to 1000
}

export interface Order {
  id: string
  status: OrderStatus
  totalAmount: number | null // null until the items are priced
  cancelReason: CancelReason | null
  items: OrderItem[]
  createdAt: string // ISO 8601, like all times here
  updatedAt: string
  // Only the demo knows how far an order is. The backend tells the status and nothing more, and the live shop says no more
  progress?: OrderProgress
  stepTimes?: Partial<Record<OrderProgress, string>>
}
export type OrderProgress = 1 | 2 | 3 | 4 // received, reserved, paid, confirmed

export interface CreateOrderInput {
  customerId: string
  items: OrderItem[] // 1 to 50
}

export interface CreateOrderResult {
  orderId: string
}

export interface Page<T> {
  items: T[]
  page: number // starts at 1
  pageSize: number // up to 100
  total: number
}

// ---------- what only this browser knows ----------
export type CartLine = OrderItem

// An order that is being placed. It stays until the shop has answered with an order, so a second try is the same order
export interface CheckoutAttempt {
  idempotencyKey: string
  cart: string // what was in the cart: with something else in it, it is another order
}

// An order placed from this browser. Nobody logs in, so this list is what "my orders" means
export interface MyOrder {
  acceptedAt: string // when the shop said yes: it is followed for a minute from here
  order: Order // as the shop answered last. A finished order never changes, so it is not asked for again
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
  // The same key gives the same order, however often it is sent
  createOrder(input: CreateOrderInput, idempotencyKey: string): Promise<CreateOrderResult>
  getOrder(id: string): Promise<Order>
  // Demo: everything pretend goes. Live: only this browser's list of orders; the orders themselves are the backend's
  resetLocal(): void
  // Calls `look` whenever the numbers may have changed; gives back how to stop that
  watchProducts(look: () => void): () => void
}
