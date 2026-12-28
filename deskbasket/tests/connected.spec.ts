import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { ORDERING_TROUBLE } from '../src/shop/texts'
import { cartCount, expect, test, type Page } from './shop'

// The front page both apps share, and the shop's half of their connection. OpsPilot's half is played here: the test writes
// down what OpsPilot would write, and says so on the channel. together.spec.ts has the real one.
const isDemo = () => test.info().project.name === 'demo'
const place = (page: Page) => page.getByRole('button', { name: /^Place (pretend )?order$/ }).click()
const placed = (page: Page) => expect(page).toHaveURL(/#\/orders\/[0-9a-f-]{32,36}$/)
const banner = (page: Page) => page.getByRole('status').filter({ hasText: ORDERING_TROUBLE })
const half = (page: Page, name: string) => page.getByRole('region', { name, exact: true })

const say = (page: Page, message: object) =>
  page.evaluate((said) => {
    const channel = new BroadcastChannel('deskbasket-opspilot-v1')
    channel.postMessage(said)
    channel.close()
  }, message)

async function badRelease(page: Page, is: 'out' | 'over', { lasts = 5 * 60_000, says = true } = {}) {
  await page.evaluate(
    ([isOut, ms]) => {
      const at = (later: number) => new Date(Date.now() + later).toISOString()
      const fault = isOut ? { state: 'active', faultId: 'f1', startedAt: at(0), expiresAt: at(ms) } : { state: 'none', since: at(0) }
      localStorage.setItem('dbk.fault', JSON.stringify(fault))
    },
    [is === 'out', lasts] as const,
  )
  const type = is === 'out' ? 'fault-started' : 'fault-resolved'
  if (says) await say(page, { v: 1, id: `f1:${type}`, type, payload: { faultId: 'f1' } })
}

test.describe('the front page', () => {
  test('has both apps side by side on a laptop, one above the other on a phone', async ({ page }) => {
    await page.goto('')
    const boxes = async () => {
      const [shop, opspilot] = await Promise.all([half(page, 'DeskBasket').boundingBox(), half(page, 'OpsPilot').boundingBox()])
      if (shop === null || opspilot === null) throw new Error('a half is missing')
      return { shop, opspilot }
    }
    const laptop = await boxes()
    expect(laptop.opspilot).toMatchObject({ x: laptop.shop.width, y: laptop.shop.y, width: laptop.shop.width, height: laptop.shop.height })
    await page.setViewportSize({ width: 390, height: 844 })
    const phone = await boxes()
    expect(phone.opspilot).toMatchObject({ x: 0, y: phone.shop.y + phone.shop.height, width: 390 })
  })

  test('opens each app in a tab of its own', async ({ page, context }) => {
    await page.goto('')
    for (const [name, address] of [['Open the shop', 'shop/'], ['Open OpsPilot', 'opspilot/']] as const) {
      const [tab] = await Promise.all([context.waitForEvent('page'), page.getByRole('link', { name }).click()])
      expect(new URL(tab.url()).pathname).toBe(`/${address}`)
      expect(await tab.evaluate(() => window.opener === null)).toBe(true)
    }
  })

  test("says what is a replay, and how often OpsPilot is right, with the numbers of OpsPilot's own results page", async ({ page }) => {
    const { agent } = JSON.parse(readFileSync(join(import.meta.dirname, '../../dashboard/public/recorded/evals.json'), 'utf8')) as { agent: { graded: number; correct: number }[] }
    const last = agent.at(-1)
    await page.goto('')
    const opspilot = half(page, 'OpsPilot')
    await expect(opspilot).toContainText("OpsPilot's investigation is a replay of a recording from a real test run, shown faster than it happened. It is not live analysis.")
    await expect(opspilot).toContainText(`In its last test it found the right cause in ${String(last?.correct)} of ${String(last?.graded)} faults. See all results`)
    await expect(opspilot.getByRole('link', { name: 'See all results' })).toHaveAttribute('href', 'opspilot/#/evals')
    await expect(page.getByText(/^Live mode: this shop talks to a real test backend\./)).toHaveCount(isDemo() ? 0 : 1)
  })

  test('says what is going on in both apps right now', async ({ page, context, shop }) => {
    await shop.fillCart({ 'SKU-2': 1 })
    await page.goto('')
    await expect(half(page, 'DeskBasket')).toContainText('No orders yet')
    await expect(half(page, 'OpsPilot')).toContainText('Fault: none')

    const customer = await context.newPage()
    await customer.goto('shop/#/checkout')
    await place(customer)
    await placed(customer)
    await expect(half(page, 'DeskBasket')).toContainText('Orders: 1 placed on this device', { timeout: 1000 })

    await badRelease(customer, 'out')
    await expect(half(page, 'OpsPilot')).toContainText(/Fault: active since \d+:\d\d:\d\d [AP]M/, { timeout: 1000 })
    await badRelease(customer, 'over')
    await expect(half(page, 'OpsPilot')).toContainText('Fault: none', { timeout: 1000 })
  })

  test('says when the browser keeps nothing', async ({ page, context }) => {
    await context.addInitScript(() => {
      Object.defineProperty(window, 'localStorage', { get: () => { throw new DOMException('blocked', 'SecurityError') } })
    })
    await page.goto('')
    await expect(page.getByRole('alert')).toContainText("Your browser blocks storage, so the demo can't run here.")
  })
})

test.describe('a bad release', () => {
  for (const says of [true, false]) {
    test(`fails the first order, not the second, until it is over (OpsPilot ${says ? 'says so' : 'only writes it down'})`, async ({ page, context, shop }) => {
      test.skip(!isDemo(), 'the live shop has no pretend trouble')
      if (!says) await context.addInitScript(() => { Reflect.deleteProperty(window, 'BroadcastChannel') })
      await shop.fillCart({ 'SKU-2': 1 })
      const opspilot = await context.newPage()
      await opspilot.goto('')
      await page.goto('shop/#/checkout')
      await badRelease(opspilot, 'out', { says })
      await expect(page.getByText(/fault|OpsPilot|release/i)).toHaveCount(0) // a customer hears nothing of it
      await expect(banner(page)).toHaveCount(0)

      await place(page)
      await expect(page.getByRole('alert')).toContainText("We couldn't place your order.")
      await expect(banner(page)).toBeVisible()
      await expect(cartCount(page)).toHaveAccessibleName('Cart 1 item')
      await page.getByRole('button', { name: 'Try again' }).click()
      await placed(page)
      await expect(banner(page)).toBeVisible()
      expect(await shop.orders(page)).toHaveLength(1)

      await badRelease(opspilot, 'over', { says })
      await expect(banner(page)).toHaveCount(0)
    })
  }

  test('is over by itself when OpsPilot is gone', async ({ page, context, shop }) => {
    test.skip(!isDemo(), 'the live shop has no pretend trouble')
    await shop.fillCart({ 'SKU-2': 1 })
    const front = await context.newPage()
    await front.goto('')
    await page.goto('shop/#/checkout')
    await badRelease(front, 'out', { lasts: 1500 })
    await expect(half(front, 'OpsPilot')).toContainText('Fault: active')
    await expect(half(front, 'OpsPilot')).toContainText('Fault: none')
    await place(page)
    await placed(page)
  })

  test("in OpsPilot's replay is nothing to the live shop", async ({ page, context, shop }) => {
    test.skip(isDemo(), 'the demo follows it')
    await shop.fillCart({ 'SKU-2': 1 })
    const front = await context.newPage()
    await front.goto('')
    await page.goto('shop/#/checkout')
    await badRelease(front, 'out')
    await expect(half(front, 'OpsPilot')).toContainText('Fault: active')
    await place(page)
    await placed(page)
    await expect(banner(page)).toHaveCount(0)
  })

  test('that ends in the replay repairs nothing in the live shop', async ({ page, context, shop }) => {
    test.skip(isDemo(), 'the demo follows it')
    await shop.fillCart({ 'SKU-2': 1 })
    await shop.nextOrder('server-error') // a real one
    const front = await context.newPage()
    await front.goto('')
    await page.goto('shop/#/checkout')
    await badRelease(front, 'out')
    await place(page)
    await expect(banner(page)).toBeVisible()
    await badRelease(front, 'over')
    await expect(half(front, 'OpsPilot')).toContainText('Fault: none')
    await expect(banner(page)).toBeVisible()
  })
})

test('the banner comes after any failed try', async ({ page, shop }) => {
  await shop.fillCart({ 'SKU-2': 1 })
  await shop.nextOrder('server-error')
  await page.goto('shop/#/checkout')
  await expect(banner(page)).toHaveCount(0)
  await place(page)
  await expect(banner(page)).toBeVisible()
  await page.getByRole('link', { name: 'My orders' }).first().click()
  await expect(banner(page)).toBeVisible()
})

test('each piece of news about an order is told once, whoever is looking', async ({ page, context, shop }) => {
  await shop.fillCart({ 'SKU-2': 2 })
  await page.goto('shop/#/checkout')
  await place(page)
  await placed(page)
  const second = await context.newPage()
  await second.goto(page.url())
  for (const tab of [page, second]) await expect(tab.getByRole('heading', { name: 'Order confirmed.' })).toBeVisible({ timeout: 15_000 })
  const told = await page.evaluate(() => JSON.parse(localStorage.getItem('dbk.events') ?? '[]') as { id: string; type: string; payload: object }[])
  expect(told.map(({ type }) => type)).toEqual(['order-placed', 'order-confirmed'])
  const id = page.url().split('/').at(-1)
  expect(told.map((event) => event.id)).toEqual([`${String(id)}:order-placed`, `${String(id)}:order-confirmed`])
  expect(told[0]?.payload).toMatchObject({ mode: test.info().project.name, orderId: id, items: [{ sku: 'SKU-2', qty: 2 }] })
  expect(told[1]?.payload).toMatchObject({ mode: test.info().project.name, orderId: id, totalAmount: 59.98 })
})

test('a tab starts again when everything pretend is gone, and not for a message it does not know', async ({ page }) => {
  let loads = 0
  page.on('load', () => (loads += 1))
  const errors: string[] = []
  page.on('pageerror', ({ message }) => errors.push(message))
  await page.goto('shop/')
  await say(page, { v: 2, id: 'x', type: 'demo-reset', payload: {} })
  await say(page, { v: 1, id: 'x', type: 'something-new', payload: {} })
  await say(page, { v: 1, id: 'f1:fault-started', type: 'fault-started', payload: { faultId: 'f1' } })
  await page.waitForTimeout(300)
  expect(loads).toBe(1)
  await Promise.all([page.waitForEvent('load'), say(page, { v: 1, id: 'x', type: 'demo-reset', payload: {} })])
  expect(loads).toBe(2)
  expect(errors).toEqual([])
})

test('"Reset demo data" on the front page empties the shop in the other tab too', async ({ page, context, shop }) => {
  test.skip(!isDemo(), 'the live shop has only a list to forget')
  await shop.fillCart({ 'SKU-2': 3 })
  const customer = await context.newPage()
  await customer.goto('shop/#/cart')
  await expect(cartCount(customer)).toHaveAccessibleName('Cart 3 items')
  await page.goto('')
  await badRelease(page, 'out')
  await page.getByRole('button', { name: 'Reset demo data' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Reset demo data' }).click()
  await expect(cartCount(customer)).toHaveAccessibleName('Cart empty')
  await expect(half(page, 'OpsPilot')).toContainText('Fault: none')
  expect(await page.evaluate(() => Object.keys(localStorage).filter((key) => key.startsWith('dbk.')))).toEqual(['dbk.version'])
})
