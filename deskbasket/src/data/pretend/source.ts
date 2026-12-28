import type { Product, ShopDataSource } from '../../shared/types'
import { ShopError } from '../errors'
import { isRecord, read, subscribe } from '../storage'
import { PRODUCTS } from './products'

// The demo's shop: it answers like the backend, from this browser
interface Stock {
  stock: number
  reserved: number
}

const isCount = (value: unknown): value is number => Number.isInteger(value) && Number(value) >= 0

// Stock as pretend orders left it. Nothing stored for a product: nobody has ordered it yet
function asStock(stored: unknown): Record<string, Stock> {
  const entries = isRecord(stored) ? stored : {}
  return Object.fromEntries(
    PRODUCTS.map(({ sku, stock }) => {
      const kept = entries[sku]
      return [sku, isRecord(kept) && isCount(kept.stock) && isCount(kept.reserved) ? { stock: kept.stock, reserved: kept.reserved } : { stock, reserved: 0 }]
    }),
  )
}

function products(): Product[] {
  const stored = read('stock', asStock)
  return PRODUCTS.map(({ sku, name, price, stock }) => {
    const now = stored[sku] ?? { stock, reserved: 0 }
    return { sku, name, price, ...now, available: Math.max(0, now.stock - now.reserved) }
  })
}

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
  watchProducts(look) {
    let before = read('stock', asStock)
    return subscribe(() => {
      const now = read('stock', asStock) // the same text is the same object (storage.ts): most writes aren't about stock
      if (now === before) return
      before = now
      look()
    })
  },
}
