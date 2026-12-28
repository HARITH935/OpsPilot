import { accessibilityProblems, expect, test, type Page } from './shop'

// Every page of both builds, on a laptop and on a phone, in a real browser: does it say which mode it is, does it fit,
// can everybody use it, and does it load nothing from anywhere else?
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
}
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
]
const SCREENS = [
  { device: 'laptop', width: 1280, height: 800 },
  { device: 'phone', width: 360, height: 740 },
]

// Anything a visitor's browser would complain about, and every request to somebody else's server
function watchForTrouble(page: Page, home: string): string[] {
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
  })
  return trouble
}

for (const { device, width, height } of SCREENS) {
  test.describe(device, () => {
    test.use({ viewport: { width, height }, contextOptions: { reducedMotion: 'reduce' } })

    for (const { address, title, heading, cart, orders, asksForNothing, only } of PAGES) {
      test(`/${address}${cart ? ' with items' : ''}${orders ? ' with orders' : ''}`, async ({ page, shop, baseURL }, { project }) => {
        test.skip(only !== undefined && only !== project.name, `a page of the ${only ?? ''} only`)
        if (cart) await shop.fillCart(cart)
        if (orders) await shop.remember('myOrders', orders.map((order) => ({ acceptedAt: at('00.000'), order })))
        const trouble = watchForTrouble(page, baseURL ?? '')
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
