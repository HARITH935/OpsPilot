import { EVENTS } from '../../shared/bridge'
import { isOrder, isProduct, isRecord } from '../../shared/guards'
import type { ApiErrorKind, Page, Product, ShopDataSource } from '../../shared/types'
import { ShopError } from '../errors'
import { forget } from '../storage'

// The real shop: the backend at /api on this same address
const NO_ANSWER_AFTER = 10_000 // ms
const PAUSES = [500, 1000, 2000] // before each new try of something that only reads
const LONGEST_PAUSE = 5000 // however long the backend asks us to wait
const LOOK_AGAIN_AFTER = 30_000

// credentials: OpsPilot runs at the same address and has a login. This is a shop for guests, so it never sends that along
async function ask(path: string, request: RequestInit = {}): Promise<unknown> {
  let answer: Response
  try {
    answer = await fetch(`/api${path}`, { ...request, credentials: 'omit', signal: AbortSignal.timeout(NO_ANSWER_AFTER) })
  } catch {
    throw new ShopError('network', { code: navigator.onLine ? 'NETWORK' : 'OFFLINE' })
  }
  if (!answer.ok) throw problemOf(answer)
  try {
    return await answer.json()
  } catch {
    throw new ShopError('unexpected', { httpStatus: answer.status })
  }
}

function problemOf(answer: Response): ShopError {
  const kinds: Partial<Record<number, ApiErrorKind>> = { 400: 'rejected', 404: 'not-found', 429: 'rate-limited' }
  const kind = kinds[answer.status] ?? (answer.status >= 500 ? 'server' : 'unexpected')
  const seconds = Number(answer.headers.get('Retry-After') ?? NaN)
  return new ShopError(kind, { httpStatus: answer.status, retryAfterSeconds: Number.isFinite(seconds) ? seconds : null })
}

// Reading changes nothing, so it may be asked again: a hiccup that is over in a second is none of the customer's business
async function read(path: string): Promise<unknown> {
  for (const pause of PAUSES) {
    try {
      return await ask(path)
    } catch (error) {
      if (!(error instanceof ShopError) || !['network', 'server', 'rate-limited'].includes(error.kind)) throw error
      const asked = Math.min((error.retryAfterSeconds ?? 0) * 1000, LONGEST_PAUSE)
      await new Promise((resolve) => setTimeout(resolve, Math.max(pause, asked)))
    }
  }
  return ask(path)
}

// The backend counts pages from 0 and sorts SKU-10 before SKU-2 (it compares letters)
function asPage(answer: unknown): Page<Product> {
  if (!isRecord(answer) || !Array.isArray(answer.content) || !answer.content.every(isProduct)) throw new ShopError('unexpected', { httpStatus: 200 })
  const items = [...answer.content].sort((a, b) => a.sku.localeCompare(b.sku, 'en', { numeric: true }))
  return { items, page: Number(answer.page) + 1, pageSize: Number(answer.size), total: Number(answer.totalElements) }
}

export const liveSource: ShopDataSource = {
  mode: 'live',
  async listProducts({ page = 1, pageSize = 100 } = {}) {
    return asPage(await read(`/products?page=${String(page - 1)}&size=${String(pageSize)}`))
  },
  async getProduct(sku) {
    const product = await read(`/products/${encodeURIComponent(sku)}`)
    if (!isProduct(product)) throw new ShopError('unexpected', { httpStatus: 200 })
    return product
  },
  // Asked once: whether to try again is the customer's decision
  async createOrder(input, idempotencyKey) {
    const headers = { 'Content-Type': 'application/json', 'Idempotency-Key': idempotencyKey }
    const answer = await ask('/orders', { method: 'POST', headers, body: JSON.stringify(input) })
    if (!isRecord(answer) || typeof answer.orderId !== 'string') throw new ShopError('unexpected', { httpStatus: 200 })
    return { orderId: answer.orderId }
  },
  // Asked once: whoever follows an order asks again in a second anyway (following.ts)
  async getOrder(id) {
    const order = await ask(`/orders/${encodeURIComponent(id)}`)
    if (!isOrder(order)) throw new ShopError('unexpected', { httpStatus: 200 })
    return order
  },
  resetLocal() {
    forget('myOrders')
    forget(EVENTS) // they name the orders too
  },
  // Nobody tells a web page that somebody else bought something, so it looks again: now and then, and on coming back
  watchProducts(look) {
    const lookIfSeen = (): void => {
      if (document.visibilityState === 'visible') look()
    }
    const timer = setInterval(lookIfSeen, LOOK_AGAIN_AFTER)
    document.addEventListener('visibilitychange', lookIfSeen)
    return () => {
      clearInterval(timer)
      document.removeEventListener('visibilitychange', lookIfSeen)
    }
  },
}
