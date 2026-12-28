import { createRequire } from 'node:module'
import { test as base, expect, type BrowserContext, type Page, type Route } from '@playwright/test'
import { PRODUCTS } from '../src/data/pretend/products'

// The same tests run on both builds. The demo has its products inside; for the live one, this file answers /api the way
// the backend does (services/inventory-service), so no test needs Docker.
type Stock = Record<string, number>
interface Shop {
  setStock(stock: Stock): Promise<void> // before the page opens
  fillCart(lines: Record<string, number>): Promise<void>
  answerProductsWith(answer: (route: Route) => Promise<void> | void): Promise<void> // live only
}

const rows = (stock: Stock) => PRODUCTS.map((product) => ({ ...product, stock: stock[product.sku] ?? product.stock })).map((product) => ({ ...product, reserved: 0, available: product.stock }))

async function answerLikeTheBackend(route: Route, stock: Stock): Promise<void> {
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
      let answer = (route: Route): Promise<void> | void => answerLikeTheBackend(route, {})
      if (project.name === 'live') await context.route('**/api/**', (route) => answer(route))
      await use({
        async setStock(stock) {
          answer = (route) => answerLikeTheBackend(route, stock)
          const kept = Object.fromEntries(Object.entries(stock).map(([sku, count]) => [sku, { stock: count, reserved: 0 }]))
          if (project.name === 'demo') await remember(context, 'stock', kept)
        },
        async fillCart(lines) {
          await remember(context, 'cart', Object.entries(lines).map(([sku, qty]) => ({ sku, qty })))
        },
        answerProductsWith(other) {
          answer = other
          return Promise.resolve()
        },
      })
    },
    { auto: true },
  ],
})

export { expect, rows, type Page, type Route }

export const cards = (page: Page) => page.getByRole('list', { name: 'Products' }).getByRole('listitem')
export const cartLines = (page: Page) => page.getByRole('list', { name: 'Items in your cart' }).getByRole('listitem')
export const card = (page: Page, name: string) => cards(page).filter({ hasText: name })
export const cartCount = (page: Page) => page.locator('header').getByRole('link', { name: /^Cart / })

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
