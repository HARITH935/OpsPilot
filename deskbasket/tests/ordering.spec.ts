import { randomUUID } from 'node:crypto'
import type { Locator } from '@playwright/test'
import { WHY_CANCELLED } from '../src/shop/texts'
import { cartCount, cartLines, expect, parcel, sayYes, steps, test, type Page } from './shop'

// Placing an order and following it, as a customer does it. The demo's clock can be turned forward; the live shop's
// stand-in finishes an order by the third question about it
const isDemo = () => test.info().project.name === 'demo'
const PLACE = /^Place (pretend )?order$/
const place = (page: Page) => page.getByRole('button', { name: PLACE }).click()
const placed = (page: Page) => expect(page).toHaveURL(/#\/orders\/[0-9a-f-]{32,36}$/)
const untilFinished = async (page: Page) => {
  if (isDemo()) await page.clock.fastForward(31_000)
}
const myOrders = (page: Page) => page.getByRole('list', { name: 'Your orders, newest first' }).getByRole('listitem')

test.beforeEach(async ({ page, shop }) => {
  if (isDemo()) await page.clock.install()
  await shop.fillCart({ 'SKU-2': 2, 'SKU-10': 1 })
})

test('an order goes from the cart to "confirmed"', async ({ page }) => {
  await parcel.watch(page)
  await page.goto('shop/#/cart')
  await page.getByRole('button', { name: 'Checkout' }).click()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Checkout')
  await expect(page.getByText('Demo Customer, 1 Sample Lane, Pretend City')).toBeVisible()
  await expect(page.getByText(isDemo() ? 'Demo Pay (pretend, no money moves)' : 'Payment is handled by the test backend. No money moves.')).toBeVisible()
  await expect(page.locator('main').getByText('$84.97')).toBeVisible()
  await expect(page.locator('main').locator('input, textarea, select')).toHaveCount(0) // nowhere to type a card number

  await place(page)
  await placed(page)
  await expect(page.getByRole('heading', { name: "We're working on your order." })).toBeVisible()
  await expect(page.getByText('Working out your total…')).toBeVisible()
  await expect(cartCount(page)).toHaveAccessibleName('Cart empty')

  await untilFinished(page)
  await expect(page.getByRole('heading', { name: 'Order confirmed.' })).toBeVisible()
  await expect(page.getByText(isDemo() ? 'Your pretend order is confirmed.' : 'Your order is confirmed.')).toBeVisible()
  await expect(steps(page)).toHaveText([/Order received.*Done/, /Items reserved.*Done/, /Payment taken.*Done/, /Order confirmed.*Done/])
  await expect(page.locator('main').getByText('$84.97')).toBeVisible()
  await expect(page.getByText(isDemo() ? /It took 4\.5 s\./ : /It took 4\.2 s\./)).toBeVisible()
  expect(await parcel.looks(page)).toEqual([isDemo() ? 'step-1' : 'working', 'step-4']) // the live shop draws no step it can't know
  await expect(page.locator('[data-parcel]')).toHaveAttribute('aria-hidden', 'true') // the list says it all

  await page.getByRole('link', { name: 'My orders' }).first().click()
  await expect(myOrders(page)).toHaveCount(1)
  await expect(myOrders(page)).toContainText('Confirmed')
  await expect(myOrders(page)).toContainText('3 items')
  await myOrders(page).getByRole('link').click()
  await page.getByRole('link', { name: 'Continue shopping' }).click()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Desk gear, fast')
})

test('an impatient customer who taps twice orders once', async ({ page, shop }) => {
  await page.goto('shop/#/checkout')
  await page.getByRole('button', { name: PLACE }).dblclick()
  await placed(page)
  expect(await shop.orders(page)).toHaveLength(1)
  expect(shop.requests.filter(({ method }) => method === 'POST')).toHaveLength(isDemo() ? 0 : 1)
})

for (const [result, reason, stopped] of [
  ['out-of-stock', 'OUT_OF_STOCK', 'Items reserved'],
  ['unknown-product', 'UNKNOWN_PRODUCT', 'Items reserved'],
  ['payment-fails', 'PAYMENT_FAILED', 'Payment taken'],
  ['timeout', 'TIMEOUT', 'Payment taken'],
] as const) {
  test(`cancelled, ${reason}: says why, and the items can go back in the cart`, async ({ page, shop }) => {
    await shop.nextOrder(result)
    await parcel.watch(page)
    await page.goto('shop/#/checkout')
    await place(page)
    await placed(page)
    await untilFinished(page)
    const alert = page.getByRole('alert')
    await expect(alert).toContainText('Order cancelled.')
    await expect(alert).toContainText(WHY_CANCELLED[reason])
    await expect(page.getByRole('link', { name: 'Go to my orders' })).toBeVisible()
    if (reason === 'TIMEOUT' && !isDemo()) await expect(page.getByText("We can't tell which step it stopped at.")).toBeVisible()
    else await expect(steps(page).filter({ hasText: 'Stopped here' })).toContainText(stopped)

    expect(await parcel.looks(page)).toEqual([isDemo() ? 'step-1' : 'working', 'cancelled'])

    await page.getByRole('button', { name: 'Put items back in cart' }).click()
    await expect(cartLines(page)).toHaveCount(2)
    await expect(cartCount(page)).toHaveAccessibleName('Cart 3 items')
  })
}

test('items go back in the cart as far as there are any', async ({ page, shop }) => {
  const at = '2026-12-28T10:00:00.000Z'
  const items = [{ sku: 'SKU-2', qty: 3 }, { sku: 'SKU-10', qty: 3 }]
  const order = { id: 'c0ffee00c0ffee00c0ffee00c0ffee00', status: 'CANCELLED', cancelReason: 'OUT_OF_STOCK', totalAmount: null, items, createdAt: at, updatedAt: at }
  await shop.setStock({ 'SKU-10': 2 })
  await shop.remember('myOrders', [{ acceptedAt: at, order }])
  await page.goto(`shop/#/orders/${order.id}`)
  await expect(page.getByText('—')).toBeVisible() // it never had a total
  await page.getByRole('button', { name: 'Put items back in cart' }).click()
  await expect(page.getByText('Some quantities changed because of stock.')).toBeVisible()
  await expect(cartLines(page).nth(0).getByRole('group')).toContainText('5') // three more than there were
  await expect(cartLines(page).nth(1).getByRole('group')).toContainText('2') // all there are
})

test.describe('an order that doesn\'t get through', () => {
  test.beforeEach(async ({ shop }) => {
    await shop.nextOrder('server-error')
  })
  const openKey = (page: Page) => page.evaluate(() => (JSON.parse(localStorage.getItem('dbk.checkout') ?? '{}') as { idempotencyKey?: string }).idempotencyKey)

  test('leaves the cart full, and "Try again" makes one order of it', async ({ page, shop }) => {
    await page.goto('shop/#/checkout')
    await place(page)
    await expect(page.getByRole('alert')).toContainText("We couldn't place your order.")
    await expect(page.getByRole('alert')).toContainText('Something went wrong on our side. Trying again is safe. It will never create two orders.')
    await expect(cartCount(page)).toHaveAccessibleName('Cart 3 items')
    const key = await openKey(page)
    await page.keyboard.press('Tab') // whoever uses the keyboard is still where the button was
    await expect(page.getByRole('button', { name: 'Try again' })).toBeFocused()
    await page.keyboard.press('Enter')
    await placed(page)
    expect((await shop.orders(page)).map((order) => order.key)).toEqual([key])
  })

  test('is still the same order after a reload', async ({ page, shop }) => {
    await page.goto('shop/#/checkout')
    await place(page)
    await expect(page.getByRole('alert')).toBeVisible()
    const key = await openKey(page)
    await page.reload()
    await expect(page.getByRole('alert')).toContainText("We're not sure your last order went through. Trying again is safe.")
    await expect(page.getByRole('link', { name: 'Check my orders' })).toBeVisible()
    await page.getByRole('button', { name: 'Try again' }).click()
    await placed(page)
    expect((await shop.orders(page)).map((order) => order.key)).toEqual([key])
  })

  test('is another order once the cart has changed', async ({ page, shop }) => {
    await page.goto('shop/#/checkout')
    await place(page)
    const key = await openKey(page)
    await page.getByRole('link', { name: 'Back to cart' }).click()
    await page.getByRole('button', { name: 'One more: Wireless Mouse' }).click()
    await page.getByRole('button', { name: 'Checkout' }).click()
    await place(page) // the usual button: this one hasn't failed
    await placed(page)
    const [order] = await shop.orders(page)
    expect(order?.items).toEqual([{ sku: 'SKU-2', qty: 3 }, { sku: 'SKU-10', qty: 1 }])
    expect(order?.key).not.toBe(key)
  })
})

test('the order goes along through the shop, and its end is told there', async ({ page }) => {
  await page.goto('shop/#/checkout')
  await place(page)
  await placed(page)
  const bar = page.getByRole('link', { name: /^Order #[0-9A-F]{4}:/ })
  await expect(bar).toBeHidden() // on its own page there is nothing to add
  await page.getByRole('link', { name: 'DeskBasket' }).click()
  await expect(bar).toContainText(isDemo() ? /(received|reserved|taken)…/ : 'Working on it…')
  await untilFinished(page)
  await expect(bar).toContainText('Confirmed')
  await bar.click()
  await expect(page.getByRole('heading', { name: 'Order confirmed.' })).toBeVisible()
  await page.getByRole('link', { name: 'Continue shopping' }).click()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Desk gear, fast')
  await expect(bar).toBeHidden() // the customer has seen it
})

test('"My orders" can be cleared, after a question', async ({ page, shop }) => {
  await page.goto('shop/#/checkout')
  await place(page)
  await placed(page)
  const id = page.url().split('/').at(-1) ?? ''
  await page.getByRole('link', { name: 'My orders' }).first().click()
  const words = isDemo() ? 'Reset demo data' : 'Forget my orders on this device'
  const button = page.getByRole('button', { name: words })
  const question = page.getByRole('dialog')
  await button.first().click()
  await expect(question).toContainText(isDemo() ? 'Clear all pretend orders and carts on this device?' : "Forget the orders listed here on this device? They stay in the shop's records.")
  await page.keyboard.press('Escape')
  await expect(question).toBeHidden()
  await expect(button.first()).toBeFocused()
  await expect(myOrders(page)).toHaveCount(1)

  await button.first().click()
  await question.getByRole('button', { name: 'Cancel' }).click()
  await expect(myOrders(page)).toHaveCount(1)

  await button.first().click()
  await sayYes(page, words)
  await expect(page.getByText(/No orders yet\./)).toBeVisible()
  await page.goto(`shop/#/orders/${id}`)
  if (isDemo()) await expect(page.getByRole('heading', { level: 1 })).toHaveText("We can't find that order.")
  else {
    await expect(page.getByRole('heading', { name: /We're working on your order\.|Order confirmed\./ })).toBeVisible() // the shop still has it
    expect(shop.requests.filter(({ path }) => path === '/api/orders').map(({ method }) => method)).toEqual(['POST']) // and was never asked for everybody's
  }
})

test.describe('on a phone', () => {
  test.use({ viewport: { width: 360, height: 640 } })

  test('the whole answer comes into view, and a new page starts at its top', async ({ page, shop }) => {
    await shop.nextOrder('server-error')
    await page.goto('shop/#/checkout')
    await place(page)
    const alert = page.getByRole('alert')
    await expect(alert).toBeVisible()
    const bars = await page.getByText(/^(Demo|Live) mode$/).boundingBox()
    await expect.poll(async () => { const box = await alert.boundingBox(); return (box?.y ?? 0) + (box?.height ?? 0) }).toBeLessThanOrEqual(bars?.y ?? 0)
    await page.getByRole('button', { name: 'Try again' }).click()
    await placed(page)
    expect(await page.evaluate(() => window.scrollY)).toBe(0)
  })
})

test.describe('the demo', () => {
  test.skip(() => !isDemo(), 'how the pretend shop works')

  const step = (page: Page, number: number) => steps(page).nth(number)
  const matsLeft = async (page: Page) => {
    await page.goto('shop/#/p/SKU-10')
    return page.locator('main').getByText(/Only \d left|Sold out/).first().innerText()
  }

  test('goes on where the time is after a reload, also for a tab that was closed', async ({ page, context }) => {
    await page.goto('shop/#/checkout')
    await place(page)
    await placed(page)
    await expect(step(page, 1)).toContainText('In progress')
    await page.clock.fastForward(1600)
    await page.reload()
    await expect(step(page, 1)).toContainText('Done')
    await expect(step(page, 2)).toContainText('In progress')
    await expect(page.locator('[data-parcel]')).toHaveAttribute('data-parcel', 'step-2')
    await expect(page.getByText('Working out your total…')).toBeHidden()
    const address = page.url()
    await page.close()
    const later = await context.newPage()
    await later.clock.install({ time: Date.now() + 3_600_000 })
    await later.goto(address)
    await expect(later.getByRole('heading', { name: 'Order confirmed.' })).toBeVisible()
    await expect(later.getByText(/It took 4\.5 s\./)).toBeVisible() // and not an hour
  })

  test('sells what it has: a confirmed order takes its items, a cancelled one gives them back', async ({ page, shop }) => {
    // The clock stands still, and moves only while the test waits: a busy computer must not finish the order too early
    const shows = (text: Locator, what: RegExp) =>
      expect.poll(async () => { await page.clock.runFor(200); return (await text.allInnerTexts()).join() }, { intervals: [20] }).toMatch(what)
    const mats = page.locator('main').getByText(/Only \d left|Sold out/).first()
    await shop.nextOrder('payment-fails')
    await page.goto('shop/#/checkout')
    await page.clock.pauseAt(Date.now() + 60_000)
    await place(page)
    await shows(step(page, 1), /Done/)
    await page.goto('shop/#/p/SKU-10')
    await shows(mats, /Only 2 left/) // held for the order
    await page.clock.runFor(2000)
    await shows(mats, /Only 3 left/) // and back on the shelf
    await page.clock.resume()

    await page.goto('shop/#/orders')
    await myOrders(page).getByRole('link').click()
    await page.getByRole('button', { name: 'Put items back in cart' }).click()
    await page.getByRole('button', { name: 'Checkout' }).click()
    await place(page)
    await placed(page)
    await untilFinished(page)
    await expect(page.getByRole('heading', { name: 'Order confirmed.' })).toBeVisible()
    expect(await matsLeft(page)).toBe('Only 2 left')
  })

  test('has a page for testers that decides about the next order, and only that one', async ({ page }) => {
    await page.goto('shop/#/test-controls')
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('For testing only')
    const next = page.getByLabel('Next order result')
    await next.selectOption('Server error')
    await page.goto('shop/#/checkout')
    await place(page)
    await expect(page.getByRole('alert')).toContainText("We couldn't place your order.")
    await page.goto('shop/#/test-controls')
    await expect(next).toHaveValue('normal')
  })
})

test('in real time, the demo\'s order takes its four steps in about 4.5 seconds', async ({ browser, baseURL }) => {
  test.skip(!isDemo(), 'the live shop doesn\'t know the steps')
  const page = await browser.newPage({ baseURL: baseURL ?? '' }) // no clock of the test's own
  await parcel.watch(page)
  await page.addInitScript(() => { localStorage.setItem('dbk.version', '1'); localStorage.setItem('dbk.cart', '[{"sku":"SKU-2","qty":1}]') })
  await page.goto('shop/#/checkout')
  await place(page)
  await placed(page)
  const from = Date.now()
  const seen: number[] = []
  for (const number of [0, 1, 2, 3]) {
    await expect(steps(page).nth(number)).toContainText('Done')
    seen.push((Date.now() - from) / 1000)
  }
  expect(seen[0]).toBeLessThan(1)
  expect(seen[3]).toBeGreaterThan(3.5)
  expect(seen[3]).toBeLessThan(6)
  expect(await parcel.looks(page)).toEqual(['step-1', 'step-2', 'step-3', 'step-4'])
  await page.close()
})

test.describe('the live shop', () => {
  test.skip(() => isDemo(), 'what the backend may answer')

  for (const { name, answer, title, body, again } of [
    { name: 'a 400', answer: { status: 400 }, title: "Some items can't be ordered.", body: 'Check the quantities in your cart.', again: false },
    { name: 'a 404', answer: { status: 404 }, title: "We can't reach the shop service.", body: "The shop isn't answering. Nothing was changed except your cart. Try again in a moment. Trying again is safe.", again: true },
    { name: 'a 503', answer: { status: 503 }, title: 'The shop is having a problem.', body: "The shop can't take orders right now. Trying again is safe. It will never create two orders.", again: true },
    { name: 'a yes without a number', answer: { status: 202, json: {} }, title: "We couldn't place your order.", body: 'Something went wrong on our side. Trying again is safe. It will never create two orders.', again: true },
    { name: 'no answer', answer: null, title: "We can't reach the shop service.", body: "The shop isn't answering. Nothing was changed except your cart. Try again in a moment. Trying again is safe.", again: true },
  ]) {
    test(`says what ${name} means`, async ({ page, shop }) => {
      shop.answerOrdersWith((route) => (answer === null ? route.abort() : route.fulfill(answer)))
      await page.goto('shop/#/checkout')
      await place(page)
      const alert = page.getByRole('alert')
      await expect(alert).toContainText(title)
      await expect(alert).toContainText(body)
      await expect(alert.getByRole('link', { name: 'Back to cart' })).toBeVisible()
      await expect(alert.getByRole('button', { name: 'Try again' })).toHaveCount(again ? 1 : 0)
      await expect(cartCount(page)).toHaveAccessibleName('Cart 3 items')
    })
  }

  test('says so when the visitor is offline', async ({ page, shop, context }) => {
    await page.goto('shop/#/checkout')
    await expect(page.getByText('$84.97')).toBeVisible()
    await context.setOffline(true)
    shop.answerOrdersWith((route) => route.abort()) // the stand-in sits inside the browser: being offline doesn't cut it off
    await place(page)
    await expect(page.getByRole('alert')).toContainText('You seem to be offline.')
    await expect(page.getByRole('alert')).toContainText('Check your connection, then try again. Trying again is safe.')
    await context.setOffline(false)
    shop.answerOrdersWith(null)
    await page.getByRole('button', { name: 'Try again' }).click()
    await placed(page)
  })

  test('waits as long as it is told after "too many requests", then sends the same order', async ({ page, shop }) => {
    shop.answerOrdersWith((route) => route.fulfill({ status: 429, headers: { 'Retry-After': '2' } }))
    await page.goto('shop/#/checkout')
    await place(page)
    const alert = page.getByRole('alert')
    await expect(alert).toContainText('Too many requests.')
    await expect(alert).toContainText('You can try again in 2 s')
    const again = alert.getByRole('button', { name: 'Try again' })
    await expect(again).toBeDisabled()
    await expect(alert).toContainText('You can try again in 1 s')
    shop.answerOrdersWith(null)
    await expect(again).toBeEnabled()
    await again.click()
    await placed(page)
    const keys = shop.requests.filter(({ method }) => method === 'POST').map(({ key }) => key)
    expect(keys).toHaveLength(2)
    expect(new Set(keys).size).toBe(1)
  })

  test('shows no more than it knows, and says when it can\'t ask', async ({ page, shop }) => {
    await page.goto('shop/#/checkout')
    await place(page)
    await placed(page)
    await expect(steps(page)).toHaveText([/Order received.*Done/, /Checking stock and taking payment….*In progress/, /Order confirmed.*Waiting/])
    shop.answerOrdersWith((route) => route.fulfill({ status: 500 }))
    const note = page.getByText('Having trouble checking your order. Still trying…')
    await expect(note).toBeVisible()
    await expect(page.getByRole('alert')).toHaveCount(0) // a question that fails is no order that fails
    await expect(steps(page).nth(1)).toContainText('In progress')
    shop.answerOrdersWith(null)
    await expect(note).toBeHidden()
    await expect(page.getByRole('heading', { name: 'Order confirmed.' })).toBeVisible()
  })

  test('says so when an order takes longer than a minute, and "Check again" asks for another minute', async ({ page, shop }) => {
    const order = { id: randomUUID(), status: 'PENDING', totalAmount: null, cancelReason: null, items: [{ sku: 'SKU-2', qty: 2, unitPrice: null }], createdAt: new Date().toISOString(), updatedAt: new Date().toISOString() }
    shop.answerOrdersWith((route) => route.fulfill(route.request().method() === 'POST' ? { status: 202, json: { orderId: order.id, status: 'PENDING' } } : { json: order }))
    const questions = () => shop.requests.filter(({ path }) => path === `/api/orders/${order.id}`).length
    const slow = page.getByRole('heading', { name: 'Still working on your order.' })
    await page.clock.install()
    await page.goto('shop/#/checkout')
    await place(page)
    await placed(page)
    await page.clock.runFor(50_000)
    await expect(page.getByRole('heading', { name: "We're working on your order." })).toBeVisible()
    await page.clock.runFor(12_000)
    await expect(slow).toBeVisible()
    await expect(page.getByRole('alert')).toHaveCount(0) // slow is not failed
    const before = questions()
    await page.clock.runFor(60_000)
    expect(questions()).toBe(before)

    await page.getByRole('button', { name: 'Check again' }).click()
    await expect(slow).toBeHidden()
    await page.clock.runFor(50_000)
    await expect(slow).toBeHidden()
    await page.clock.runFor(12_000)
    await expect(slow).toBeVisible()
    order.status = 'CONFIRMED'
    await page.getByRole('button', { name: 'Check again' }).click()
    await expect(page.getByRole('heading', { name: 'Order confirmed.' })).toBeVisible()
  })

  test('has no page for testers, and nothing in its files that makes an order fail', async ({ page, request }) => {
    await page.goto('shop/#/test-controls')
    await expect(page.getByRole('heading', { level: 1 })).toHaveText("That page doesn't exist.")
    const scripts = await page.evaluate(() => performance.getEntriesByType('resource').map(({ name }) => name).filter((name) => name.endsWith('.js')))
    for (const script of scripts) {
      const text = await (await request.get(script)).text()
      expect(['For testing only', 'payment-fails', 'ORDER_SERVICE_ERROR', 'nextResult'].filter((word) => text.includes(word)).map((word) => `${word} in ${script}`)).toEqual([])
    }
  })
})
