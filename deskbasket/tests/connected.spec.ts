import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { ORDERING_TROUBLE } from '../src/shop/texts'
import { cartCount, expect, sayYes, steps, test, type Page } from './shop'

// The front page both apps share, and the shop's half of their connection. OpsPilot's half is played here: the test writes
// down what OpsPilot would write, and says so on the channel. together.spec.ts has the real one.
const isDemo = () => test.info().project.name === 'demo'
const place = (page: Page) => page.getByRole('button', { name: /^Place (pretend )?order$/ }).click()
const placed = (page: Page) => expect(page).toHaveURL(/#\/orders\/[0-9a-f-]{32,36}$/)
const banner = (page: Page) => page.getByRole('status').filter({ hasText: ORDERING_TROUBLE })
const half = (page: Page, name: string) => page.getByRole('region', { name, exact: true })
// What the chip says about the bad release. In the live shop it is only the replay's, and can't speak for the real one
const out = () => (isDemo() ? /Fault: active since \d+:\d\d:\d\d [AP]M/ : 'OpsPilot replay: fault phase')
const over = () => (isDemo() ? 'Fault: none' : 'OpsPilot replay: no fault')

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
      const { startedAt = at(0) } = JSON.parse(localStorage.getItem('dbk.fault') ?? '{}') as { startedAt?: string }
      const fault = isOut ? { state: 'active', faultId: 'f1', startedAt: at(0), expiresAt: at(ms) } : { state: 'none', since: at(0), startedAt }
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

  test('leads to the code', async ({ page, context }) => {
    await context.route('https://github.com/**', (route) => route.fulfill({ contentType: 'text/html', body: 'The code' })) // no test asks GitHub
    await page.goto('')
    const [tab] = await Promise.all([context.waitForEvent('page'), page.getByRole('link', { name: 'See the code' }).click()])
    await expect(tab).toHaveURL('https://github.com/HARITH935/OpsPilot')
    expect(await tab.evaluate(() => window.opener === null)).toBe(true)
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
    await expect(half(page, 'OpsPilot')).toContainText(over())

    const customer = await context.newPage()
    await customer.goto('shop/#/checkout')
    await place(customer)
    await placed(customer)
    await expect(half(page, 'DeskBasket')).toContainText('Orders: 1 placed on this device', { timeout: 1000 })

    await badRelease(customer, 'out')
    await expect(half(page, 'OpsPilot')).toContainText(out(), { timeout: 1000 })
    await badRelease(customer, 'over')
    await expect(half(page, 'OpsPilot')).toContainText(over(), { timeout: 1000 })
  })

  test('says when the browser keeps nothing', async ({ page, context }) => {
    await context.addInitScript(() => {
      Object.defineProperty(window, 'localStorage', { get: () => { throw new DOMException('blocked', 'SecurityError') } })
    })
    await page.goto('')
    await expect(page.getByRole('alert')).toContainText("Your browser blocks storage, so the demo can't run here.")
    await expect(page.getByRole('link', { name: 'See the code' })).toBeVisible() // there is still something to see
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
    await expect(half(front, 'OpsPilot')).toContainText(out())
    await expect(half(front, 'OpsPilot')).toContainText(over())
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
    await expect(half(front, 'OpsPilot')).toContainText(out())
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
    await expect(half(front, 'OpsPilot')).toContainText(over())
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
  await sayYes(page, 'Reset demo data')
  await expect(cartCount(customer)).toHaveAccessibleName('Cart empty')
  await expect(half(page, 'OpsPilot')).toContainText(over())
  expect(await page.evaluate(() => Object.keys(localStorage).filter((key) => key.startsWith('dbk.')))).toEqual(['dbk.version'])
})

test.describe('recruiter mode', () => {
  const band = (page: Page) => page.getByRole('complementary', { name: 'Recruiter mode' })
  const press = (page: Page) => page.getByRole('switch', { name: /^Recruiter mode/ }).click()
  // An OpsPilot that reads all there is
  const opspilotReads = async (page: Page) => {
    await page.evaluate(() => {
      const events = JSON.parse(localStorage.getItem('dbk.events') ?? '[]') as { id: string }[]
      localStorage.setItem('dbk.seen', JSON.stringify(Object.fromEntries(events.map(({ id }) => [id, new Date().toISOString()]))))
    })
    await say(page, { v: 1, id: 's1', type: 'events-seen', payload: {} })
  }

  test('shows under an order what OpsPilot was told, and when it read it', async ({ page, shop }) => {
    await shop.fillCart({ 'SKU-2': 1 })
    await page.goto('shop/#/checkout')
    await expect(band(page)).toHaveCount(0)
    await press(page)
    await expect(band(page)).toContainText('Replay of a recording')
    await expect(band(page)).toContainText(over())
    await expect(band(page)).toContainText('No orders yet.')

    await place(page)
    await placed(page)
    const first = steps(page).first()
    await expect(first).toContainText('Sent to OpsPilotWaiting for OpsPilot')
    await expect(first).toContainText('Saved until OpsPilot is open')
    await opspilotReads(page)
    await expect(first).toContainText(/Seen by OpsPilot, \d+:\d\d:\d\d [AP]M/)
    await expect(page.getByRole('heading', { name: 'Order confirmed.' })).toBeVisible({ timeout: 10_000 })
    await expect(steps(page).last()).toContainText('Sent to OpsPilot')
    await expect(band(page)).toContainText('Last order: 1 ok, 0 failed')
    const id = page.url().split('/').at(-1)
    const see = page.getByRole('paragraph').filter({ hasText: 'See this in OpsPilot' })
    await expect(see.getByRole('link')).toHaveAttribute('href', `../opspilot/?order=${String(id)}`)
    await expect(see).toContainText('Replay of a recording')

    await badRelease(page, 'out')
    await expect(band(page)).toContainText(out())
    await press(page)
    await expect(page.getByText(/OpsPilot|fault/i)).toHaveCount(0)
  })

  test('says it under the step where the order stopped', async ({ page, shop }) => {
    await shop.remember('recruiter', true)
    await shop.fillCart({ 'SKU-2': 1 })
    await shop.nextOrder('payment-fails')
    await page.goto('shop/#/checkout')
    await place(page)
    await placed(page)
    await expect(steps(page).filter({ hasText: 'Stopped here' })).toContainText(/^Payment taken.*Sent to OpsPilot/, { timeout: 10_000 })
    await expect(steps(page).filter({ hasText: 'Sent to OpsPilot' })).toHaveCount(2)
  })

  test('has a dot for each of the last ten tries to order', async ({ page, shop }) => {
    const at = (second: number) => new Date(Date.now() - (60 - second) * 1000).toISOString()
    const failed = [1, 4, 11] // of twelve: the first of them is no longer among the last ten
    const events = Array.from({ length: 12 }, (_, index) => index).flatMap((index): object[] => {
      const payload = { mode: 'demo', occurredAt: at(index) }
      if (failed.includes(index)) return [{ v: 1, id: `t${String(index)}:order-failed`, type: 'order-failed', payload: { ...payload, attemptId: `t${String(index)}`, httpStatus: 500, errorCode: 'SERVER_ERROR', itemCount: 1 } }]
      const orderId = `o${String(index)}`
      return [
        { v: 1, id: `${orderId}:order-placed`, type: 'order-placed', payload: { ...payload, orderId, items: [{ sku: 'SKU-2', qty: 1 }] } },
        { v: 1, id: `${orderId}:order-cancelled`, type: 'order-cancelled', payload: { ...payload, orderId, reason: 'PAYMENT_FAILED' } }, // it was placed: no failed try
      ]
    })
    await shop.remember('events', events)
    await shop.remember('recruiter', true)
    await page.goto('shop/')
    await expect(band(page)).toContainText('Last 10 orders: 8 ok, 2 failed')
    const dots = await band(page).locator('[data-attempt]').evaluateAll((all) => all.map((dot) => dot.getAttribute('data-attempt')))
    expect(dots).toEqual(['ok', 'ok', 'failed', 'ok', 'ok', 'ok', 'ok', 'ok', 'ok', 'failed'])
  })

  test('counts three failed ones of ten while the bad release is out', async ({ page, shop }) => {
    test.skip(!isDemo(), 'the live shop has no pretend trouble')
    await shop.remember('recruiter', true)
    await page.goto('shop/')
    await badRelease(page, 'out')
    const again = page.getByRole('button', { name: 'Try again' })
    for (let tries = 0; tries < 10; tries += 1) {
      if (await again.isVisible()) {
        await again.click() // the same order once more is another try
        await placed(page)
        continue
      }
      await page.evaluate(() => { localStorage.setItem('dbk.cart', JSON.stringify([{ sku: 'SKU-2', qty: 1 }])) })
      await page.goto('shop/#/checkout')
      await page.reload()
      await place(page)
      await expect(again.or(page.getByRole('heading', { name: "We're working on your order." }))).toBeVisible()
    }
    await expect(band(page)).toContainText('Last 10 orders: 7 ok, 3 failed')
    const dots = await band(page).locator('[data-attempt]').evaluateAll((all) => all.map((dot) => dot.getAttribute('data-attempt')))
    expect(dots.flatMap((dot, index) => (dot === 'failed' ? index + 1 : []))).toEqual([1, 5, 8])
  })
})

const clock = (iso: string) => new Intl.DateTimeFormat('en-US', { hour: 'numeric', minute: '2-digit', second: '2-digit' }).format(new Date(iso))

test("the shop's pulse has the bad release where OpsPilot says it was, and new orders at once", async ({ page, context, shop }) => {
  const now = Date.now()
  const ago = (seconds: number) => new Date(now - seconds * 1000).toISOString()
  const placedAt = (orderId: string, seconds: number) => ({ v: 1, id: `${orderId}:order-placed`, type: 'order-placed', payload: { mode: 'demo', occurredAt: ago(seconds), orderId, items: [{ sku: 'SKU-2', qty: 1 }] } })
  const failed = { v: 1, id: 't1:order-failed', type: 'order-failed', payload: { mode: 'demo', occurredAt: ago(200), attemptId: 't1', httpStatus: 500, errorCode: 'SERVER_ERROR', itemCount: 1 } }
  // One failed in the very moment the bad release came, one went through when it had just gone
  await shop.remember('events', [placedAt('a', 300), failed, placedAt('b', 80)])
  await shop.remember('fault', { state: 'none', since: ago(80), startedAt: ago(200) })
  await shop.fillCart({ 'SKU-2': 1 })
  await page.goto('')
  const [start, end] = isDemo() ? ['Fault started', 'Fixed'] : ['OpsPilot replay: fault phase', 'OpsPilot replay: fixed']
  const strip = page.getByRole('img', { name: /^The last \d+ minutes?\./ })
  await expect(strip).toHaveAccessibleName(`The last 5 minutes. Placed or confirmed: 2. Failed or cancelled: 1. ${start}: ${clock(ago(200))}. ${end}: ${clock(ago(80))}.`)
  await strip.scrollIntoViewIfNeeded()
  for (const words of [start, end]) await expect(strip.getByText(words, { exact: true })).toBeVisible()
  const middle = async (tick: string) => {
    const box = await strip.locator(`[data-pulse=${tick}] path`).last().boundingBox()
    return (box?.x ?? 0) + (box?.width ?? 0) / 2
  }
  const fault = await strip.locator('[data-pulse=fault]').boundingBox()
  expect(Math.abs((fault?.x ?? 0) - (await middle('failed')))).toBeLessThan(2)
  expect(Math.abs((fault?.x ?? 0) + (fault?.width ?? 0) - (await middle('ok')))).toBeLessThan(2)
  expect(fault?.width).toBeGreaterThan(200)
  const numbers = page.locator('dl dd .sr-only')
  await expect(numbers).toHaveText(['2', '0', '1', '1'])

  const customer = await context.newPage()
  await customer.goto('shop/#/checkout')
  await place(customer)
  await placed(customer)
  await expect(strip.locator('[data-pulse=ok]')).toHaveCount(3, { timeout: 1000 })
  await expect(numbers).toHaveText(['3', '0', '1', '1'])
})

test('the tour goes on when each thing has happened, and a reload takes nothing away', async ({ page: front, context, shop }) => {
  await context.clock.install()
  const tour = (tab: Page) => tab.getByRole('complementary', { name: 'Tour' })
  const REPLAY = "OpsPilot's investigation is a replay of a recording. It is not live analysis."
  await front.goto('')
  await expect(tour(front)).toHaveCount(0)
  await front.getByRole('button', { name: 'Take the tour' }).click()
  await expect(tour(front)).toContainText('Step 1 of 6')
  const [customer] = await Promise.all([context.waitForEvent('page'), tour(front).getByRole('link', { name: 'Open the shop' }).click()])
  // Both tabs are at the same step, and one of them also after it was loaded again
  const isAt = async (step: number, title: string, hint: string) => {
    for (const tab of [customer, front]) {
      await expect(tour(tab)).toContainText(`Step ${String(step)} of 6${title}${hint}`)
      await expect(tour(tab).getByText(REPLAY)).toHaveCount(step === 2 || step === 5 ? 1 : 0)
    }
    const again = step % 2 === 0 ? customer : front
    await again.reload()
    await expect(tour(again)).toContainText(`Step ${String(step)} of 6${title}${hint}`)
  }
  const order = async () => {
    await customer.goto('shop/#/p/SKU-2')
    await customer.locator('main').getByRole('button', { name: 'Add to cart' }).click()
    await customer.goto('shop/#/checkout')
    await place(customer)
  }
  const goesThrough = async () => {
    await placed(customer)
    await expect(async () => {
      await context.clock.fastForward(5000)
      await expect(customer.getByRole('heading', { name: 'Order confirmed.' })).toBeVisible({ timeout: 300 })
    }).toPass()
  }

  await expect(customer.getByRole('complementary', { name: 'Recruiter mode' })).toBeVisible() // the tour tells of OpsPilot anyway
  await isAt(1, 'Place an order', 'Put anything in the cart and check out.')
  await order()
  await goesThrough()
  const start: [string, string] = isDemo() ? ['Start the replay in OpsPilot', 'A bad release goes out.'] : ['Start the OpsPilot replay (a recording)', 'And type “make bad-release” in the project’s folder: only that breaks the real shop.']
  await isAt(2, ...start)
  await badRelease(customer, 'out')
  const fails: [string, string] = isDemo() ? ['Place another order', 'The bad release is out, so this one fails.'] : ['Keep placing orders until one fails', 'About 3 in 10 fail while the bad release is on.']
  await isAt(3, ...fails)
  if (!isDemo()) await shop.nextOrder('server-error') // its bad release is a real one
  await order()
  await expect(customer.getByRole('alert')).toContainText("We couldn't place your order.")
  await isAt(4, 'Press “Try again”', 'The shop kept your cart, and the same order goes through.')
  await customer.getByRole('button', { name: 'Try again' }).click()
  await placed(customer)
  await isAt(5, 'In OpsPilot, reject the first answer and approve the second', isDemo() ? 'The first one is wrong. The second one repairs the shop.' : 'The first one is wrong. The second one repairs the shop in the recording, not the real one.')
  await goesThrough()
  await badRelease(customer, 'over')
  const last: [string, string] = isDemo() ? ['Place one more order', 'The old version is back: ordering works again.'] : ['Type “make rollback”, then place one more order', 'Only the command brings the old version back in the real shop.']
  await isAt(6, ...last)
  await order()
  await goesThrough()
  for (const tab of [customer, front]) await expect(tour(tab)).toContainText(isDemo() ? /All 6 steps doneThat was the whole story\.3 orders, 1 failed, fixed at \d+:\d\d:\d\d [AP]M\./ : 'All 6 steps doneThat was the whole story.3 orders, 1 failed.')

  await tour(front).getByRole('button', { name: 'Restart tour' }).click()
  await isAt(1, 'Place an order', 'Put anything in the cart and check out.')
  await tour(customer).getByRole('button', { name: 'Skip tour' }).click()
  for (const tab of [customer, front]) await expect(tour(tab)).toHaveCount(0)
})
