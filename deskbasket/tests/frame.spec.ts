import { createRequire } from 'node:module'
import { expect, test, type Page } from '@playwright/test'

// Every page of both builds, on a laptop and on a phone, in a real browser: does it say which mode it is, does it fit,
// can everybody use it, and does it load nothing from anywhere else?
const AXE = createRequire(import.meta.url).resolve('axe-core/axe.min.js')

const MODE_LINES: Record<string, { label: string; line: string }> = {
  demo: { label: 'Demo mode', line: 'Demo only. DeskBasket is a pretend shop. Orders are pretend and stay in your browser.' },
  live: { label: 'Live mode', line: 'Test shop. Orders go to a real test backend. No real money moves and nothing is delivered.' },
}

const PAGES = [
  { address: '', title: 'DeskBasket + OpsPilot', heading: 'DeskBasket + OpsPilot' },
  { address: 'shop/', title: 'DeskBasket', heading: 'Desk gear, fast' },
  { address: 'shop/#/search?q=usb', title: 'Search | DeskBasket', heading: 'Results for "usb"' },
  { address: 'shop/#/p/SKU-0', title: 'Product | DeskBasket', heading: "We can't find that product." },
  { address: 'shop/#/cart', title: 'Cart | DeskBasket', heading: 'Your cart is empty.' },
  { address: 'shop/#/orders', title: 'My orders | DeskBasket', heading: 'My orders' },
  { address: 'shop/#/orders/nobodys', title: 'Your order | DeskBasket', heading: "We can't find that order." },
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

// axe-core knows the rules of accessible pages (contrast, names, roles, order of headings…). It reports what breaks one
async function accessibilityProblems(page: Page): Promise<string[]> {
  await page.addScriptTag({ path: AXE })
  return page.evaluate(async () => {
    const { axe } = window as unknown as { axe: typeof import('axe-core') }
    const { violations } = await axe.run(document, { resultTypes: ['violations'] })
    return violations.map(({ impact, id, nodes }) => `${impact ?? '?'} ${id}: ${nodes.map((node) => node.html).join(' ')}`)
  })
}

for (const { device, width, height } of SCREENS) {
  test.describe(device, () => {
    test.use({ viewport: { width, height }, contextOptions: { reducedMotion: 'reduce' } })

    for (const { address, title, heading } of PAGES) {
      test(`/${address}`, async ({ page, baseURL }, { project }) => {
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
        expect(trouble).toEqual([])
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

test('whoever asks for less motion gets none', async ({ page }) => {
  const moving = () => page.evaluate(() => document.getAnimations().filter((animation) => animation.playState === 'running').length)
  await page.goto('shop/')
  await expect.poll(moving).toBeGreaterThan(0) // the light passing over the places of the products
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await expect.poll(moving).toBe(0)
  await page.getByRole('link', { name: 'Cart' }).first().click()
  await expect(page.locator('main')).toHaveCSS('opacity', '1')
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
