import { randomUUID } from 'node:crypto'
import { createRequire } from 'node:module'
import { test as base, expect, type BrowserContext, type Page, type Route } from '@playwright/test'
import type { NextResult } from '../src/data/pretend/engine'
import { PRODUCTS } from '../src/data/pretend/products'
import type { CancelReason, OrderItem } from '../src/shared/types'

// The same tests run on both builds. The demo has its shop inside; for the live one, this file answers /api the way the
// backend does (services/inventory-service, services/order-service), so no test needs Docker.
type Stock = Record<string, number>
type Answer = (route: Route) => Promise<void> | void
export interface Placed {
  key: string
  items: OrderItem[]
}
interface Shop {
  // Before the page opens
  setStock(stock: Stock): Promise<void>
  fillCart(lines: Record<string, number>): Promise<void>
  remember(name: string, value: unknown): Promise<void>
  nextOrder(result: NextResult): Promise<void>
  // Every order the shop has made, newest first
  orders(page: Page): Promise<Placed[]>
  // Live only
  answerProductsWith(answer: Answer): void
  answerOrdersWith(answer: Answer | null): void // null: like the backend again
  requests: { method: string; path: string; key: string | undefined }[]
}

const rows = (stock: Stock) => PRODUCTS.map((product) => ({ ...product, stock: stock[product.sku] ?? product.stock })).map((product) => ({ ...product, reserved: 0, available: product.stock }))

async function answerProducts(route: Route, stock: Stock): Promise<void> {
  const { pathname } = new URL(route.request().url())
  const all = rows(stock)
  if (pathname === '/api/products') {
    const byLetters = all.sort((a, b) => (a.sku < b.sku ? -1 : 1)) // SKU-10 before SKU-2, like the database
    await route.fulfill({ json: { content: byLetters, page: 0, size: 100, totalElements: all.length, totalPages: 1 } })
    return
  }
  const product = all.find(({ sku }) => pathname === `/api/products/${sku}`)
  await (product === undefined ? route.fulfill({ status: 404, json: { title: 'Not Found', status: 404 } }) : route.fulfill({ json: product }))
}

const REASONS: Partial<Record<NextResult, CancelReason>> = {
  'out-of-stock': 'OUT_OF_STOCK',
  'unknown-product': 'UNKNOWN_PRODUCT',
  'payment-fails': 'PAYMENT_FAILED',
  timeout: 'TIMEOUT',
}

// An order is finished by the third question about it, so no test has to wait for a clock
class PretendOrderService {
  next: NextResult = 'normal'
  readonly orders: (Placed & { id: string; result: NextResult; asked: number; at: number })[] = []

  async answer(route: Route): Promise<void> {
    const request = route.request()
    const id = new URL(request.url()).pathname.split('/')[3]
    if (request.method() === 'POST') await this.place(route)
    else if (id === undefined || !/^[0-9a-f-]{36}$/.test(id)) await route.fulfill({ status: 400, json: { title: 'Bad Request', status: 400 } })
    else await this.tell(route, id)
  }

  private async place(route: Route): Promise<void> {
    const key = route.request().headers()['idempotency-key'] ?? ''
    const { items } = route.request().postDataJSON() as { items: OrderItem[] }
    const result = this.next
    this.next = 'normal'
    if (result === 'server-error') return route.fulfill({ status: 500, json: { title: 'Internal Server Error', status: 500 } })
    const known = this.orders.find((order) => order.key === key)
    const order = known ?? { id: randomUUID(), key, items, result, asked: 0, at: Date.now() }
    if (known === undefined) this.orders.unshift(order)
    return route.fulfill({ status: 202, json: { orderId: order.id, status: 'PENDING' } })
  }

  private async tell(route: Route, id: string): Promise<void> {
    const order = this.orders.find((each) => each.id === id)
    if (order === undefined) return route.fulfill({ status: 404, json: { title: 'Not Found', status: 404 } })
    order.asked += 1
    const reason = REASONS[order.result]
    const finished = order.asked > 2
    const cents = order.items.reduce((sum, { sku, qty }) => sum + qty * Math.round((PRODUCTS.find((each) => each.sku === sku)?.price ?? 0) * 100), 0)
    return route.fulfill({
      json: {
        id,
        customerId: 'guest-of-the-test',
        status: !finished ? 'PENDING' : reason === undefined ? 'CONFIRMED' : 'CANCELLED',
        totalAmount: !finished || reason === 'OUT_OF_STOCK' || reason === 'UNKNOWN_PRODUCT' ? null : cents / 100,
        cancelReason: finished ? (reason ?? null) : null,
        items: order.items.map((item) => ({ ...item, unitPrice: null })),
        createdAt: new Date(order.at).toISOString(),
        updatedAt: new Date(order.at + (finished ? 4200 : 0)).toISOString(),
      },
    })
  }
}

// Something the browser remembers from an earlier visit. Put there once: a reload or a second tab finds what the shop made of it
const remember = (context: BrowserContext, name: string, value: unknown) =>
  context.addInitScript(
    ([key, text]) => {
      if (localStorage.getItem(`put there: ${key}`) !== null) return
      localStorage.setItem(`put there: ${key}`, 'yes')
      localStorage.setItem('dbk.version', '1')
      localStorage.setItem(`dbk.${key}`, text)
    },
    [name, JSON.stringify(value)] as const,
  )

export const test = base.extend<{ shop: Shop }>({
  shop: [
    async ({ context }, use, { project }) => {
      const isDemo = project.name !== 'live'
      const service = new PretendOrderService()
      let products: Answer = (route) => answerProducts(route, {})
      let orders: Answer | null = null
      const shop: Shop = {
        requests: [],
        async setStock(stock) {
          products = (route) => answerProducts(route, stock)
          const kept = Object.fromEntries(Object.entries(stock).map(([sku, count]) => [sku, { stock: count, reserved: 0 }]))
          if (isDemo) await remember(context, 'pretend', { orders: [], stock: kept })
        },
        async fillCart(lines) {
          await remember(context, 'cart', Object.entries(lines).map(([sku, qty]) => ({ sku, qty })))
        },
        async remember(name, value) {
          await remember(context, name, value)
        },
        async nextOrder(result) {
          service.next = result
          if (isDemo) await remember(context, 'nextResult', result)
        },
        async orders(page) {
          if (!isDemo) return service.orders
          const stored = await page.evaluate(() => localStorage.getItem('dbk.pretend'))
          const { orders: made } = JSON.parse(stored ?? '{"orders":[]}') as { orders: { idempotencyKey: string; items: OrderItem[] }[] }
          return made.map(({ idempotencyKey, items }) => ({ key: idempotencyKey, items }))
        },
        answerProductsWith(other) {
          products = other
        },
        answerOrdersWith(other) {
          orders = other
        },
      }
      if (!isDemo) {
        await context.route('**/api/**', async (route) => {
          const request = route.request()
          const path = new URL(request.url()).pathname
          shop.requests.push({ method: request.method(), path, key: request.headers()['idempotency-key'] })
          if (path.startsWith('/api/orders')) await (orders?.(route) ?? service.answer(route))
          else await products(route)
        })
      }
      await use(shop)
    },
    { auto: true },
  ],
})

export { expect, rows, type Page, type Route }

export const cards = (page: Page) => page.getByRole('list', { name: 'Products' }).getByRole('listitem')
export const cartLines = (page: Page) => page.getByRole('list', { name: 'Items in your cart' }).getByRole('listitem')
export const card = (page: Page, name: string) => cards(page).filter({ hasText: name })
export const cartCount = (page: Page) => page.locator('header').getByRole('link', { name: /^Cart / })
export const steps = (page: Page) => page.getByRole('list', { name: 'Steps of your order' }).getByRole('listitem')

// Every look the drawn parcel has had since the page was opened. Call `watch` before that
export const parcel = {
  watch: (page: Page) =>
    page.addInitScript(() => {
      const looks: string[] = []
      Object.assign(window, { looks })
      new MutationObserver(() => {
        const look = document.querySelector('[data-parcel]')?.getAttribute('data-parcel')
        if (typeof look === 'string' && look !== looks.at(-1)) looks.push(look)
      }).observe(document, { childList: true, subtree: true, attributes: true, attributeFilter: ['data-parcel'] })
    }),
  looks: (page: Page) => page.evaluate(() => (window as unknown as { looks: string[] }).looks),
}

// The answer to the question before "Reset demo data" or "Forget my orders". The page then loads itself again: a test that
// goes on sooner runs into that
export async function sayYes(page: Page, name: string): Promise<void> {
  await Promise.all([page.waitForEvent('load'), page.getByRole('dialog').getByRole('button', { name }).click()])
}

const AXE = createRequire(import.meta.url).resolve('axe-core/axe.min.js')

// axe-core knows the rules of accessible pages (contrast, names, roles, order of headings…). It reports what breaks one
export async function accessibilityProblems(page: Page): Promise<string[]> {
  await page.addScriptTag({ path: AXE })
  return page.evaluate(async () => {
    const { axe } = window as unknown as { axe: typeof import('axe-core') }
    const { violations } = await axe.run(document, { resultTypes: ['violations'] })
    return violations.map(({ impact, id, nodes }) => `${impact ?? '?'} ${id}: ${nodes.map((node) => node.html).join(' ')}`)
  })
}

// Everything the Tab key stops at, and those of them that don't show it: a ring of 2 px or more that stands out (3:1) from
// what is behind it. The link that skips to the content is left out: it can be seen only while it has the focus
export async function stopsOfTheTabKey(page: Page): Promise<{ stops: number; withoutRing: string[] }> {
  const withoutRing: string[] = []
  let stops = 0
  while (stops < 120) {
    await page.keyboard.press('Tab')
    const stop = await page.evaluate(() => {
      const element = document.activeElement
      if (!(element instanceof HTMLElement) || element === document.body || element.dataset.stop !== undefined) return null
      element.dataset.stop = 'been here'
      if (element.getAttribute('href') === '#content') return { ring: true, html: '' }
      const parts = (colour: string): number[] => (colour.match(/[\d.]+/g) ?? []).map(Number)
      const light = (colour: string): number => {
        const [red = 0, green = 0, blue = 0] = parts(colour).map((part) => (part / 255 <= 0.04045 ? part / 255 / 12.92 : ((part / 255 + 0.055) / 1.055) ** 2.4))
        return 0.2126 * red + 0.7152 * green + 0.0722 * blue
      }
      let behind: Element | null = element.parentElement
      while (behind !== null && (parts(getComputedStyle(behind).backgroundColor)[3] ?? 1) === 0) behind = behind.parentElement
      const back = light(behind === null ? 'rgb(255, 255, 255)' : getComputedStyle(behind).backgroundColor)
      const ring = [getComputedStyle(element), getComputedStyle(element, '::after')].some(({ outlineStyle, outlineWidth, outlineColor }) => {
        const front = light(outlineColor)
        return outlineStyle === 'solid' && parseFloat(outlineWidth) >= 2 && (Math.max(front, back) + 0.05) / (Math.min(front, back) + 0.05) >= 3
      })
      return { ring, html: element.outerHTML.slice(0, 160) }
    })
    if (stop === null) break
    stops += 1
    if (!stop.ring) withoutRing.push(stop.html)
  }
  return { stops, withoutRing }
}

// Every word on the page, also those that are only read out
export const wordsOf = (page: Page): Promise<string> =>
  page.evaluate(() => {
    const labels = [...document.querySelectorAll('[aria-label], [title], [alt], [placeholder]')]
    return [document.title, document.body.innerText, ...labels.flatMap((element) => ['aria-label', 'title', 'alt', 'placeholder'].map((name) => element.getAttribute(name) ?? ''))].join('\n')
  })
