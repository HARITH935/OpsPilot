import { accessibilityProblems, cards, expect, stopsOfTheTabKey, test, wordsOf, type Page } from './shop'

// Every page of both builds, on a laptop and on a phone, in a real browser: does it say which mode it is, does it fit,
// can everybody use it, does it promise nothing that isn't so, and does it load nothing from anywhere else?
const MODE_LINES: Record<string, { label: string; line: string }> = {
  demo: { label: 'Demo mode', line: 'Demo only. DeskBasket is a pretend shop. Orders are pretend and stay in your browser.' },
  live: { label: 'Live mode', line: 'Test shop. Orders go to a real test backend. No real money moves and nothing is delivered.' },
}

interface PageToSee {
  address: string
  title: string
  heading: string
  cart?: Record<string, number>
  asksForNothing?: boolean
  only?: string
  orders?: object[]
  recruiter?: string // the name of the test: what recruiter mode shows here
  tour?: number // how many of its steps are done
}
// A pretend shop has no ratings, no sales and no deliveries, and its drawings are flat
const PROMISES = /\b(ratings?|reviews?|stars|best.?sellers?|discounts?|on sale|selling fast|hurry|trusted by|delivery|deliveries|3D)\b|% off|[★⭐]/i
const BEHIND_THE_SHOP = /fault|OpsPilot|bad release/i // nothing for a customer

const at = (second: string) => `2026-12-28T10:00:${second}Z`
const MOUSE = [{ sku: 'SKU-2', qty: 2 }]
const DONE = { id: 'a1b2c3d4a1b2c3d4a1b2c3d4a1b2c3d4', status: 'CONFIRMED', totalAmount: 59.98, cancelReason: null, items: MOUSE, createdAt: at('00.000'), updatedAt: at('04.500') }
const CANCELLED = { ...DONE, id: 'f0f1f2f3f0f1f2f3f0f1f2f3f0f1f2f3', status: 'CANCELLED', cancelReason: 'PAYMENT_FAILED', updatedAt: at('03.000') }
const PAGES: PageToSee[] = [
  { address: '', title: 'DeskBasket + OpsPilot', heading: 'DeskBasket + OpsPilot' },
  { address: 'shop/', title: 'DeskBasket', heading: 'Desk gear, fast' },
  { address: 'shop/#/?category=workspace', title: 'Workspace | DeskBasket', heading: 'Workspace' },
  { address: 'shop/#/search?q=usb', title: 'Search | DeskBasket', heading: 'Results for "usb"' },
  { address: 'shop/#/search?q=zebra', title: 'Search | DeskBasket', heading: 'Results for "zebra"' },
  { address: 'shop/#/p/SKU-5', title: 'Noise-Cancelling Headphones | DeskBasket', heading: 'Noise-Cancelling Headphones' },
  { address: 'shop/#/p/SKU-0', title: 'Product | DeskBasket', heading: "We can't find that product.", asksForNothing: true },
  { address: 'shop/#/cart', title: 'Cart | DeskBasket', heading: 'Your cart is empty.' },
  { address: 'shop/#/cart', title: 'Cart | DeskBasket', heading: 'Your cart', cart: { 'SKU-1': 2, 'SKU-10': 5, 'SKU-77': 1 } },
  { address: 'shop/#/checkout', title: 'Checkout | DeskBasket', heading: 'Checkout', cart: { 'SKU-1': 2, 'SKU-10': 1 } },
  { address: 'shop/#/orders', title: 'My orders | DeskBasket', heading: 'My orders' },
  { address: 'shop/#/orders', title: 'My orders | DeskBasket', heading: 'My orders', orders: [DONE, CANCELLED] },
  { address: `shop/#/orders/${DONE.id}`, title: 'Order #A1B2 | DeskBasket', heading: 'Order #A1B2', orders: [DONE] },
  { address: `shop/#/orders/${CANCELLED.id}`, title: 'Order #F0F1 | DeskBasket', heading: 'Order #F0F1', orders: [CANCELLED] },
  { address: 'shop/#/orders/nobodys', title: 'Your order | DeskBasket', heading: "We can't find that order.", asksForNothing: true },
  { address: 'shop/#/test-controls', title: 'For testing only | DeskBasket', heading: 'For testing only', only: 'demo' },
  { address: 'shop/#/nowhere', title: 'Page not found | DeskBasket', heading: "That page doesn't exist." },
  { address: '', title: 'DeskBasket + OpsPilot', heading: 'DeskBasket + OpsPilot', recruiter: 'the pulse and the tour', tour: 1 },
  { address: 'shop/', title: 'DeskBasket', heading: 'Desk gear, fast', cart: { 'SKU-1': 2 }, recruiter: 'the dots and the tour', tour: 1 },
  { address: 'shop/#/orders', title: 'My orders | DeskBasket', heading: 'My orders', orders: [DONE], recruiter: "the tour's end", tour: 6 },
  { address: `shop/#/orders/${DONE.id}`, title: 'Order #A1B2 | DeskBasket', heading: 'Order #A1B2', orders: [DONE], recruiter: 'what OpsPilot has seen' },
  { address: `shop/#/orders/${CANCELLED.id}`, title: 'Order #F0F1 | DeskBasket', heading: 'Order #F0F1', orders: [CANCELLED], recruiter: "what OpsPilot hasn't seen" },
]

// The last five minutes, as the two apps wrote them down: orders, a bad release that broke one of them, and its end
function lastMinutes(mode: string): Record<string, unknown> {
  const ago = (seconds: number) => new Date(Date.now() - seconds * 1000).toISOString()
  const told = (type: string, about: string, seconds: number, payload: object) => ({ v: 1, id: `${about}:${type}`, type, payload: { mode, occurredAt: ago(seconds), ...payload } })
  const events = [
    told('order-placed', DONE.id, 280, { orderId: DONE.id, items: MOUSE }),
    told('order-confirmed', DONE.id, 275, { orderId: DONE.id, totalAmount: 59.98 }),
    told('order-failed', 'try-1', 150, { attemptId: 'try-1', httpStatus: 500, errorCode: 'SERVER_ERROR', itemCount: 1 }),
    told('order-placed', CANCELLED.id, 140, { orderId: CANCELLED.id, items: MOUSE }),
    told('order-cancelled', CANCELLED.id, 137, { orderId: CANCELLED.id, reason: 'PAYMENT_FAILED' }),
  ]
  const fault = { state: 'active', faultId: 'f1', startedAt: ago(200), expiresAt: ago(-120) }
  const steps = [275, 200, 150, 140, 60, 20].map(ago)
  return { events, fault, seen: { [`${DONE.id}:order-placed`]: ago(279), [`${DONE.id}:order-confirmed`]: ago(274) }, steps, startedAt: ago(300) }
}
const SCREENS = [
  { device: 'laptop', width: 1280, height: 800 },
  { device: 'phone', width: 360, height: 740 },
]

// Anything a visitor's browser would complain about, and every request to somebody else's server. The demo is only files:
// once they are loaded, it asks nobody anything
function watchForTrouble(page: Page, home: string, isDemo: boolean): string[] {
  const trouble: string[] = []
  page.on('console', (message) => {
    if (message.type() === 'error' || message.type() === 'warning') trouble.push(`console: ${message.text()}`)
  })
  page.on('pageerror', (error) => trouble.push(`error: ${error.message}`))
  page.on('requestfailed', (request) => trouble.push(`failed: ${request.url()}`))
  page.on('response', (response) => {
    if (response.status() >= 400) trouble.push(`${String(response.status())}: ${response.url()}`)
  })
  page.on('request', (request) => {
    if (!request.url().startsWith(home) && !request.url().startsWith('data:')) trouble.push(`another host: ${request.url()}`)
    if (isDemo && !['document', 'script', 'stylesheet', 'font', 'image', 'other'].includes(request.resourceType())) trouble.push(`the demo asks ${request.url()}`)
  })
  return trouble
}

for (const { device, width, height } of SCREENS) {
  test.describe(device, () => {
    test.use({ viewport: { width, height }, contextOptions: { reducedMotion: 'reduce' } })

    for (const { address, title, heading, cart, orders, asksForNothing, only, recruiter, tour } of PAGES) {
      const more = recruiter === undefined ? `${cart ? ' with items' : ''}${orders ? ' with orders' : ''}` : ` in recruiter mode: ${recruiter}`
      test(`/${address}${more}`, async ({ page, shop, baseURL }, { project }) => {
        test.skip(only !== undefined && only !== project.name, `a page of the ${only ?? ''} only`)
        if (cart) await shop.fillCart(cart)
        if (orders) await shop.remember('myOrders', orders.map((order) => ({ acceptedAt: at('00.000'), order })))
        if (recruiter !== undefined) {
          const { steps, startedAt, ...stored } = lastMinutes(project.name)
          for (const [name, value] of Object.entries({ ...stored, recruiter: true })) await shop.remember(name, value)
          if (tour !== undefined) await shop.remember('tour', { startedAt, done: (steps as string[]).slice(0, tour) })
        }
        const trouble = watchForTrouble(page, baseURL ?? '', project.name === 'demo')
        await page.goto(address)

        await expect(page).toHaveTitle(title)
        await expect(page.getByRole('heading', { level: 1 })).toHaveText(heading) // exactly one, or this fails
        const { label, line } = MODE_LINES[project.name] ?? { label: '?', line: '?' }
        await expect(page.getByText(label, { exact: true })).toBeInViewport({ ratio: 1 })
        await expect(page.getByText(line)).toBeInViewport({ ratio: 1 })

        const sizes = await page.evaluate(() => ({ content: document.documentElement.scrollWidth, screen: window.innerWidth }))
        expect(sizes.content, 'no sideways scroll').toBeLessThanOrEqual(sizes.screen)
        expect(await page.evaluate(() => [...document.fonts].map((font) => `${font.family} ${font.status}`))).toEqual(['Manrope loaded'])
        expect(await accessibilityProblems(page)).toEqual([])
        const words = await wordsOf(page)
        expect(words).not.toMatch(PROMISES)
        if (address.startsWith('shop/') && recruiter === undefined && only === undefined) expect(words).not.toMatch(BEHIND_THE_SHOP)
        const { stops, withoutRing } = await stopsOfTheTabKey(page)
        expect(stops).toBeGreaterThan(3)
        expect(withoutRing).toEqual([])
        // The browser itself notes the backend's "no" to a product or an order that doesn't exist, on these pages only
        expect(trouble.filter((each) => !(asksForNothing && project.name === 'live' && /\b40[04]\b/.test(each)))).toEqual([])
      })
    }
  })
}

test('the first stop of the Tab key skips to the content', async ({ page }) => {
  await page.goto('shop/#/cart')
  await page.keyboard.press('Tab')
  const skip = page.getByRole('link', { name: 'Skip to content' })
  await expect(skip).toBeFocused()
  await expect(skip).toBeInViewport({ ratio: 1 })
  await page.keyboard.press('Enter')
  await expect(page.locator('main')).toBeFocused()
  await expect(page).toHaveURL(/#\/cart$/) // still the same page
  await page.keyboard.press('Tab')
  await expect(page.getByRole('link', { name: 'Browse products' })).toBeFocused()
})

test('typing in the search box leads to the results and keeps the cursor', async ({ page }) => {
  await page.goto('shop/')
  const box = page.getByRole('searchbox', { name: 'Search products' })
  await box.click()
  await page.keyboard.type('usb hub')
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Results for "usb hub"')
  await expect(page).toHaveURL(/#\/search\?q=usb%20hub$/)
  await expect(box).toBeFocused()
  await expect(box).toHaveValue('usb hub')
  await page.goBack() // once, not once per letter
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Desk gear, fast')
  await expect(box).toHaveValue('')
})

// How many lines of the first page's words (title, sentence, button and link) have a piece of the desk behind them
const linesOnTheDesk = (page: Page) =>
  page.locator('h1, h1 + p, h1 ~ div :is(a, button)').evaluateAll((words) => {
    const lines = words.flatMap((each) => {
      const range = document.createRange()
      range.selectNodeContents(each)
      return [...range.getClientRects()]
    })
    const isDrawn = (each: Element) => each instanceof SVGElement && !(each instanceof SVGSVGElement) // the whole picture is an empty box
    return lines.filter(({ left, right, top, bottom }) => {
      for (let x = left; x <= right; x += 8) if (document.elementsFromPoint(x, (top + bottom) / 2).some(isDrawn)) return true
      return false
    }).length
  })

test('on a phone no words of the first page lie on the desk', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  for (const width of [320, 345, 350, 360, 390, 430]) {
    await page.setViewportSize({ width, height: 740 })
    await page.goto('')
    await expect(page.getByRole('link', { name: 'See the code' })).toBeInViewport({ ratio: 1 })
    expect(await linesOnTheDesk(page), `lines with the desk behind them, at ${String(width)} px`).toBe(0)
  }
})

// Half a laptop's screen, with OpsPilot in the other half, or a tablet: more than a phone has, less than a laptop
test('in a window of middle size no words are covered and nothing sticks out', async ({ page, shop }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await shop.fillCart({ 'SKU-1': 2 })
  for (const width of [640, 700, 768, 900, 1024]) {
    await page.setViewportSize({ width, height: 800 })
    await page.goto('')
    await expect(page.getByRole('button', { name: 'Take the tour' })).toBeVisible()
    expect(await linesOnTheDesk(page), `lines on the first page with the desk behind them, at ${String(width)} px`).toBe(0)

    await page.goto('shop/')
    await expect(cards(page)).toHaveCount(10)
    const stickOut = await cards(page).evaluateAll((all) => all.filter((each) => [...each.querySelectorAll('p, button')].some((part) => part.getBoundingClientRect().right > each.getBoundingClientRect().right)).length)
    expect(stickOut, `products with a part outside their card, at ${String(width)} px`).toBe(0)
    const { room, needed } = await page.locator('header input').evaluate((box: HTMLInputElement) => {
      const { paddingLeft, paddingRight, font } = getComputedStyle(box)
      const pen = document.createElement('canvas').getContext('2d')
      if (pen === null) throw new Error('no canvas to measure with')
      pen.font = font
      return { room: box.clientWidth - parseFloat(paddingLeft) - parseFloat(paddingRight), needed: pen.measureText(box.placeholder).width }
    })
    expect(room, `room to read "Search desk gear", at ${String(width)} px`).toBeGreaterThanOrEqual(needed)
  }
})

test('a new page starts at the top, and a screen reader hears its title', async ({ page }) => {
  await page.goto('shop/')
  await page.mouse.wheel(0, 600)
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(100)
  await page.getByRole('link', { name: 'My orders' }).click()
  await expect(page.getByRole('heading', { name: 'My orders' })).toBeFocused()
  expect(await page.evaluate(() => window.scrollY)).toBe(0)
  await expect(page.getByRole('link', { name: 'My orders' })).toHaveAttribute('aria-current', 'page')
})

test('there is no checkout without a cart', async ({ page }) => {
  await page.goto('shop/#/checkout')
  await expect(page).toHaveURL(/#\/cart$/)
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Your cart is empty.')
})


test('the first page opens the shop in a tab of its own', async ({ page, context }) => {
  await page.goto('')
  const [shop] = await Promise.all([context.waitForEvent('page'), page.getByRole('link', { name: 'Open the shop' }).click()])
  await expect(shop).toHaveURL(/\/shop\/$/)
  await expect(shop.getByRole('heading', { level: 1 })).toHaveText('Desk gear, fast')
})

test('the licences of the libraries and of the font go out with the site', async ({ request }) => {
  const libraries = await (await request.get('licenses.md')).text()
  for (const name of ['react', 'gsap', 'lucide-react']) expect(libraries).toContain(`## ${name} - `)
  expect(await (await request.get('assets/manrope-OFL.txt')).text()).toContain('SIL OPEN FONT LICENSE')
})
