import { randomText } from '../../lib/random'
import { isItem, isRecord, isTime } from '../../shared/guards'
import type { Order, Product, ShopDataSource } from '../../shared/types'
import { ShopError } from '../errors'
import { alone, read, startFresh, subscribe, write } from '../storage'
import { badReleaseStrikes } from './badRelease'
import { takeNextResult } from './controls'
import { accept, advance, available, nextChange, NEXT_RESULTS, type PretendOrder, type Stock, type World } from './engine'
import { PRODUCTS } from './products'

// The demo's shop: it answers like the backend, from this browser. Orders and stock lie in one piece, because they change
// together: no tab ever sees one without the other.
const NAME = 'pretend'
const ANSWERS_AFTER = 400 // ms, for placing an order
const MOST_ORDERS = 50

const isCount = (value: unknown): value is number => Number.isInteger(value) && Number(value) >= 0

const isPretendOrder = (value: unknown): value is PretendOrder =>
  isRecord(value) &&
  typeof value.id === 'string' &&
  typeof value.idempotencyKey === 'string' &&
  NEXT_RESULTS.some((each) => each === value.fate) &&
  ['PENDING', 'CONFIRMED', 'CANCELLED'].includes(value.status as string) &&
  [1, 2, 3, 4].includes(value.progress as number) &&
  isRecord(value.stepTimes) &&
  isTime(value.createdAt) &&
  Array.isArray(value.items) &&
  value.items.every(isItem)

// Nothing stored for a product: nobody has ordered it yet
function asWorld(stored: unknown): World {
  const { orders, stock }: Record<string, unknown> = isRecord(stored) ? stored : {}
  const kept = isRecord(stock) ? stock : {}
  const shelf = (sku: string, first: number): Stock[string] => {
    const now = kept[sku]
    return isRecord(now) && isCount(now.stock) && isCount(now.reserved) ? { stock: now.stock, reserved: now.reserved } : { stock: first, reserved: 0 }
  }
  return {
    orders: Array.isArray(orders) ? orders.filter(isPretendOrder) : [],
    stock: Object.fromEntries(PRODUCTS.map(({ sku, stock: first }) => [sku, shelf(sku, first)])),
  }
}

const priceOf = (sku: string): number => PRODUCTS.find((each) => each.sku === sku)?.price ?? 0

// What is stored is the shop at the moment of the newest order. What has happened since is worked out
const shopNow = (): World => advance(read(NAME, asWorld), Date.now(), priceOf)

function products(): Product[] {
  const { stock } = shopNow()
  return PRODUCTS.map(({ sku, name, price }) => ({ sku, name, price, ...(stock[sku] ?? { stock: 0, reserved: 0 }), available: available(stock, sku) }))
}

const asAnswer = ({ id, status, totalAmount, cancelReason, items, createdAt, updatedAt, progress, stepTimes }: PretendOrder): Order => ({
  id, status, totalAmount, cancelReason, items, createdAt, updatedAt, progress, stepTimes,
})

const brokenDown = (): ShopError => new ShopError('server', { httpStatus: 500, code: 'ORDER_SERVICE_ERROR' })

export const pretendSource: ShopDataSource = {
  mode: 'demo',
  listProducts({ page = 1, pageSize = 100 } = {}) {
    const all = products()
    return Promise.resolve({ items: all.slice((page - 1) * pageSize, page * pageSize), page, pageSize, total: all.length })
  },
  getProduct(sku) {
    const product = products().find((each) => each.sku === sku)
    return product === undefined ? Promise.reject(new ShopError('not-found', { httpStatus: 404 })) : Promise.resolve(product)
  },
  async createOrder(input, idempotencyKey) {
    await new Promise((resolve) => setTimeout(resolve, ANSWERS_AFTER))
    return alone(() => {
      if (badReleaseStrikes()) throw brokenDown() // before anything else, like in the backend: also for an order it has
      const { orders, stock } = shopNow()
      const same = orders.find((order) => order.idempotencyKey === idempotencyKey)
      if (same !== undefined) return { orderId: same.id }
      const fate = takeNextResult()
      if (fate === 'server-error') throw brokenDown()
      const order = accept(randomText(32, '0123456789abcdef'), input, idempotencyKey, fate, Date.now())
      write(NAME, { stock, orders: [order, ...orders].slice(0, MOST_ORDERS) })
      return { orderId: order.id }
    })
  },
  getOrder(id) {
    const order = shopNow().orders.find((each) => each.id === id)
    return order === undefined ? Promise.reject(new ShopError('not-found', { httpStatus: 404 })) : Promise.resolve(asAnswer(order))
  },
  resetLocal: startFresh,
  // The numbers change when somebody orders, here or in another tab, and with every step of an order that is under way
  watchProducts(look) {
    let timer: ReturnType<typeof setTimeout> | undefined
    let before = read(NAME, asWorld)
    const waitForNextStep = (): void => {
      clearTimeout(timer)
      const at = nextChange(shopNow())
      if (at !== null) timer = setTimeout(() => { look(); waitForNextStep() }, Math.max(0, at - Date.now()))
    }
    const stop = subscribe(() => {
      const now = read(NAME, asWorld) // the same text is the same object (storage.ts): most writes aren't about this
      if (now === before) return
      before = now
      look()
      waitForNextStep()
    })
    waitForNextStep()
    return () => {
      clearTimeout(timer)
      stop()
    }
  },
}
