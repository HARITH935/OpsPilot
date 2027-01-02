import { execFile } from 'node:child_process'
import { join } from 'node:path'
import { promisify } from 'node:util'
import type { APIRequestContext, BrowserContext, Locator } from '@playwright/test'
import { PRODUCTS } from '../src/data/pretend/products'
import { showPrice } from '../src/lib/money'
import type { Order, Product } from '../src/shared/types'
import { NOT_REACHED, ORDERING_TROUBLE } from '../src/shop/texts'
import { card, cards, cartCount, expect, test, wordsOf, type Page } from './shop'

// The shop as it runs on a computer with Docker: this website, the gateway, the four services, Kafka and the databases
// (`make up` and `make web`). Nothing here is pretended and no clock is turned; only OpsPilot's replay is a recording.
//   SHOP_URL=http://localhost:8080/ npm run test:browser
test.describe.configure({ mode: 'serial', timeout: 10 * 60_000 }) // the story takes 2 minutes, with bad luck 5
test.use({ contextOptions: { reducedMotion: 'reduce' } }) // for the pictures: nothing is caught halfway

const run = promisify(execFile)
const make = async (target: string) => (await run('make', [target], { cwd: join(import.meta.dirname, '../..') })).stdout

const ORDER_PAGE = /#\/orders\/([0-9a-f-]{36})$/
const TOTAL = '$149.97' // a keyboard and two mice, as the backend adds it up

const tour = (tab: Page) => tab.getByRole('complementary', { name: 'Tour' })
const says = (shop: Page, text: string) => shop.getByRole('status').filter({ hasText: text })
const answer = (opspilot: Page, cause: string) => opspilot.getByRole('heading', { name: `Its answer: ${cause}` })
const picture = (page: Page, name: string) => page.screenshot({ path: test.info().outputPath(`${name}.png`) })

async function newTab(context: BrowserContext, link: Locator): Promise<Page> {
  const [tab] = await Promise.all([context.waitForEvent('page'), link.click()])
  return tab
}

interface List<T> {
  content: T[]
  totalElements: number
}
async function ask<T>(request: APIRequestContext, path: string): Promise<T> {
  const answered = await request.get(path)
  expect(answered.status(), path).toBe(200)
  return (await answered.json()) as T
}

// What became of an order that was sent: its number, or null and a message on the page
async function outcome(shop: Page): Promise<string | null> {
  await expect.poll(async () => ORDER_PAGE.test(shop.url()) || (await shop.getByRole('alert').isVisible()), { timeout: 20_000 }).toBe(true)
  return ORDER_PAGE.exec(shop.url())?.[1] ?? null
}

async function order(shop: Page): Promise<string | null> {
  await shop.goto('shop/')
  await card(shop, 'Mechanical Keyboard').getByRole('button', { name: /^Add/ }).click()
  await card(shop, 'Wireless Mouse').getByRole('button', { name: /^Add/ }).click()
  await card(shop, 'Wireless Mouse').getByRole('button', { name: /^One more/ }).click()
  await cartCount(shop).click()
  await shop.getByRole('button', { name: 'Checkout' }).click()
  await shop.getByRole('button', { name: 'Place order' }).click()
  return outcome(shop)
}

// For when nothing is broken
async function goodOrder(shop: Page): Promise<string> {
  const number = await order(shop)
  expect(number, 'the number of an order that had no reason to fail').not.toBeNull()
  return number ?? ''
}

const done = (shop: Page) => shop.getByRole('heading', { name: 'Order confirmed.' })
async function confirmed(shop: Page, within = 30_000): Promise<void> {
  await expect(done(shop)).toBeVisible({ timeout: within })
  await expect(shop.getByRole('region', { name: 'What you ordered' })).toContainText(`Total${TOTAL}`)
  await expect(shop.getByRole('alert')).toHaveCount(0)
}

// While the bad release runs. When half of the last 20 calls failed, the gateway leaves the order service alone for 30
// seconds, and for 30 more if two of the next three fail: in that time the shop can't hear that the order is done. It
// asks for a minute and then shows a button for one more, and a customer would press it
async function confirmedInTheEnd(shop: Page): Promise<void> {
  const again = shop.getByRole('button', { name: 'Check again' })
  await expect(done(shop).or(again)).toBeVisible({ timeout: 70_000 })
  if (await again.isVisible()) await again.click()
  await confirmed(shop, 70_000)
}

test('the shelf has the products of the backend, and every page comes from the same address', async ({ page, request }) => {
  const { content } = await ask<List<Product>>(request, 'api/products?page=0&size=100')
  expect(content).toHaveLength(10)
  await page.goto('shop/')
  await expect(cards(page).getByRole('heading')).toHaveText(content.map(({ name }) => name))
  for (const { name, price } of content) await expect(card(page, name)).toContainText(showPrice(price))
  await expect(page.getByText('Live mode', { exact: true })).toBeVisible()
  await page.goto('opspilot/')
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Watch OpsPilot find a bad release')
  await page.goto('')
  await expect(page.getByText('Live mode: this shop talks to a real test backend.')).toBeVisible()
})

test('customers order, a bad release breaks the real shop, and after the rollback they order again', async ({ page: front, context, request, baseURL }) => {
  const earlier = (await ask<List<Order>>(request, 'api/orders?size=1')).totalElements
  const taken: string[] = []
  const keys: (string | undefined)[] = [] // of every try, also of those that failed
  const elsewhere: string[] = []
  context.on('request', (sent) => {
    if (sent.method() === 'POST') keys.push(sent.headers()['idempotency-key'])
    if (!sent.url().startsWith(baseURL ?? '?')) elsewhere.push(sent.url())
  })
  const isAt = async (step: number) => { for (const tab of [front, shop]) await expect(tour(tab)).toContainText(`Step ${String(step)} of 6`) }

  await front.goto('')
  await front.getByRole('button', { name: 'Take the tour' }).click()
  await picture(front, '1 the first page')
  const shop = await newTab(context, tour(front).getByRole('link', { name: 'Open the shop' }))
  await isAt(1)
  taken.push(await goodOrder(shop))
  await picture(shop, '2 an order on its way')
  await confirmed(shop)
  await picture(shop, '3 an order confirmed')
  await isAt(2)

  await make('bad-release')
  const opspilot = await newTab(context, tour(shop).getByRole('link', { name: 'Open OpsPilot' }))
  await expect(opspilot.getByText('make bad-release')).toBeVisible()
  await opspilot.getByRole('button', { name: 'Start the replay' }).click()
  await isAt(3)

  // About 3 in 10 orders fail. So do 3 in 10 questions about an order that was taken, and those alarm nobody
  for (let number = await order(shop); number !== null; number = await order(shop)) {
    taken.push(number)
    await confirmedInTheEnd(shop)
    expect(taken.length, 'orders without one failure').toBeLessThan(40)
  }
  await expect(shop.getByRole('alert')).toContainText(/We couldn't place your order\.|The shop is having a problem\./) // the second: the gateway's circuit is open
  await expect(shop.getByRole('alert')).toContainText('Trying again is safe. It will never create two orders.')
  await expect(says(shop, ORDERING_TROUBLE)).toBeVisible()
  await expect(cartCount(shop)).toHaveAccessibleName('Cart 3 items')
  await picture(shop, '4 an order failed')
  await isAt(4)

  const failed = keys.length - 1
  await expect(async () => {
    await shop.getByRole('button', { name: 'Try again' }).click()
    const number = await outcome(shop)
    expect(number).not.toBeNull()
    taken.push(number ?? '')
  }).toPass({ intervals: [1000], timeout: 90_000 })
  expect(new Set(keys.slice(failed)).size, 'keys for one order, however often it was sent').toBe(1)
  await confirmedInTheEnd(shop)
  await isAt(5)

  await expect(answer(opspilot, 'a bug in the code')).toBeVisible({ timeout: 60_000 })
  await picture(opspilot, '5 the first answer, a wrong one')
  await opspilot.getByRole('button', { name: 'No, reject it' }).click()
  await expect(answer(opspilot, 'a bad release')).toBeVisible({ timeout: 60_000 })
  await opspilot.getByRole('button', { name: 'Yes, go back' }).click()
  await expect(opspilot.getByText('make rollback')).toBeVisible({ timeout: 30_000 })
  await picture(opspilot, '6 the second answer, approved')
  await isAt(6)
  await expect(tour(shop)).toContainText('Type “make rollback”, then place one more order')

  expect(await make('fault-status')).toContain('release v2-bad') // the replay has repaired nothing here
  await make('rollback')
  expect(await make('fault-status')).toContain('release v1')
  // If the gateway's circuit was open, it lets orders through again after half a minute
  await expect(async () => { for (let time = 0; time < 5; time += 1) await ask(request, 'api/orders?size=1') }).toPass({ timeout: 60_000 })
  for (let time = 0; time < 3; time += 1) {
    taken.push(await goodOrder(shop))
    await confirmed(shop)
  }
  await expect(says(shop, ORDERING_TROUBLE)).toHaveCount(0)
  for (const tab of [front, shop]) await expect(tour(tab)).toContainText('That was the whole story.')
  await picture(front, '7 the whole story')
  await shop.goto('shop/#/orders')
  await picture(shop, '8 all orders of this customer')

  // No order lost, and none made twice
  const { content, totalElements } = await ask<List<Order>>(request, 'api/orders?size=100')
  expect(totalElements - earlier).toBe(taken.length)
  const made = content.slice(0, taken.length)
  expect(made.map(({ id }) => id).sort()).toEqual([...taken].sort())
  expect(made.filter(({ status }) => status !== 'CONFIRMED')).toEqual([])
  expect(elsewhere).toEqual([])
})

test("without the service that knows the products, the shop says that it can't be reached and shows none", async ({ page }) => {
  await run('docker', ['stop', 'opspilot-inventory-service'])
  try {
    await page.goto('shop/')
    await expect(says(page, NOT_REACHED.title)).toBeVisible({ timeout: 40_000 }) // after three more tries
    await expect(page.getByRole('alert')).toContainText("We couldn't load products.")
    await expect(cards(page)).toHaveCount(0)
    const words = await wordsOf(page)
    expect(PRODUCTS.filter(({ name }) => words.includes(name))).toEqual([])
    await picture(page, '9 nobody answers')
  } finally {
    await run('docker', ['start', 'opspilot-inventory-service'])
  }
  await expect(async () => {
    await says(page, NOT_REACHED.title).getByRole('button', { name: 'Try again' }).click({ timeout: 15_000 })
    await expect(cards(page)).toHaveCount(10, { timeout: 15_000 })
  }).toPass({ timeout: 120_000 })
  await expect(says(page, NOT_REACHED.title)).toHaveCount(0)
})
