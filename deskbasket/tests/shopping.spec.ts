import { PRODUCTS } from '../src/data/pretend/products'
import { showPrice } from '../src/lib/money'
import { NOT_REACHED } from '../src/shop/texts'
import { card, cards, cartCount, cartLines, expect, rows, test, wordsOf, type Page, type Route } from './shop'

// Finding products and filling a cart, as a customer does it
const names = (page: Page) => cards(page).getByRole('heading')
const away = (page: Page) => page.getByRole('status').filter({ hasText: NOT_REACHED.title })
const LESS_MOTION = { contextOptions: { reducedMotion: 'reduce' as const } }

test('home shows the ten products of the backend, in order, with prices in dollars', async ({ page }) => {
  await page.goto('shop/')
  await expect(names(page)).toHaveText(PRODUCTS.map(({ name }) => name))
  for (const { name, price } of PRODUCTS) await expect(card(page, name)).toContainText(showPrice(price))
  await expect(card(page, 'Desk Mat')).toContainText('Only 3 left')
  await expect(cards(page).filter({ hasText: /Only \d+ left/ })).toHaveCount(1)
})

test('search follows the typing, without loading the page again', async ({ page }) => {
  await page.goto('shop/')
  await page.evaluate(() => { (window as unknown as { sameVisit: boolean }).sameVisit = true })
  const box = page.getByRole('searchbox')
  await box.fill('key')
  await expect(names(page)).toHaveText(['Mechanical Keyboard'])
  await expect(page.getByText('1 product', { exact: true })).toBeVisible()
  await box.fill('keyzzz')
  await expect(page.getByText('No products match "keyzzz".')).toBeVisible()
  await page.getByRole('link', { name: 'Show all products' }).click()
  await expect(cards(page)).toHaveCount(10)
  expect(await page.evaluate(() => (window as unknown as { sameVisit?: boolean }).sameVisit)).toBe(true)
})

test('each category shows its products, and Back brings the last one back', async ({ page }) => {
  const expected = {
    'Typing and Pointing': ['Mechanical Keyboard', 'Wireless Mouse'],
    'Display and Audio': ['4K Monitor 27-inch', 'Noise-Cancelling Headphones', 'HD Webcam'],
    'Storage and Hubs': ['USB-C Hub', 'Portable SSD 1 TB'],
    Workspace: ['Laptop Stand', 'Ergonomic Office Chair', 'Limited Edition Desk Mat'],
  }
  await page.goto('shop/')
  const categories = page.getByRole('navigation', { name: 'Categories' })
  for (const [category, products] of Object.entries(expected)) {
    await categories.getByRole('link', { name: category }).click()
    await expect(names(page)).toHaveText(products)
    await expect(categories.getByRole('link', { name: category })).toHaveAttribute('aria-current', 'true')
  }
  await page.goBack()
  await expect(names(page)).toHaveText(expected['Storage and Hubs'])
  await categories.getByRole('link', { name: 'All' }).click()
  await expect(cards(page)).toHaveCount(10)
})

test('a product goes in the cart from its card and from its page, and is still there after a reload', async ({ page }) => {
  await page.goto('shop/')
  await card(page, 'Wireless Mouse').getByRole('button', { name: 'Add Wireless Mouse to the cart' }).click()
  await expect(cartCount(page)).toHaveAccessibleName('Cart 1 item')
  await card(page, 'Wireless Mouse').getByRole('button', { name: 'One more' }).click()
  await expect(cartCount(page)).toHaveAccessibleName('Cart 2 items')

  await page.getByRole('link', { name: 'USB-C Hub' }).click()
  await page.getByRole('button', { name: 'One more: USB-C Hub' }).click()
  await page.getByRole('button', { name: 'Add to cart' }).click()
  await expect(page.getByText('2 in your cart.')).toBeVisible()
  await expect(cartCount(page)).toHaveAccessibleName('Cart 4 items')

  await page.reload()
  await page.getByRole('link', { name: 'View cart' }).first().click()
  await expect(cartLines(page)).toHaveCount(2)
  await expect(cartLines(page).nth(0)).toContainText('$59.98')
  await expect(cartLines(page).nth(1)).toContainText('$79.00')
  await expect(page.getByText('$138.98')).toBeVisible()
})

test('the cart stops at what there is', async ({ page }) => {
  await page.goto('shop/')
  const mat = card(page, 'Desk Mat')
  await mat.getByRole('button', { name: /^Add/ }).click()
  for (let more = 0; more < 4; more++) await mat.getByRole('button', { name: 'One more' }).click()
  await expect(page.getByText("That's all we have right now.")).toHaveCount(1) // said once, though asked twice
  await expect(cartCount(page)).toHaveAccessibleName('Cart 3 items')

  await mat.getByRole('link').click() // on its page, none can be added on top
  await page.getByRole('button', { name: 'Add to cart' }).click()
  await expect(page.getByText('3 in your cart.')).toBeVisible()
})

test('and at 1000 of one item', async ({ page, shop }) => {
  await shop.setStock({ 'SKU-2': 5000 })
  await shop.fillCart({ 'SKU-2': 1000 })
  await page.goto('shop/#/cart')
  await page.getByRole('button', { name: 'One more: Wireless Mouse' }).click()
  await expect(page.getByText('You can order up to 1000 of one item.')).toBeVisible()
  await expect(cartCount(page)).toHaveAccessibleName('Cart 1000 items')
})

test('no checkout while the cart holds more than there is', async ({ page, shop }) => {
  await shop.setStock({ 'SKU-10': 2, 'SKU-4': 0 })
  await shop.fillCart({ 'SKU-10': 3, 'SKU-4': 1, 'SKU-77': 1, 'SKU-1': 1 })
  await page.goto('shop/#/cart')
  const line = (text: string) => cartLines(page).filter({ hasText: text })
  await expect(line('Desk Mat')).toContainText('Only 2 left')
  await expect(line('4K Monitor')).toContainText('Sold out')
  await expect(line('SKU-77')).toContainText('This item is no longer sold here.')
  const checkout = page.getByRole('button', { name: 'Checkout' })
  await expect(checkout).toBeDisabled()

  await page.getByRole('button', { name: 'Fix quantities' }).click()
  await expect(cartLines(page)).toHaveCount(3) // the monitor is gone, the mats are two
  await expect(line('Desk Mat')).not.toContainText('Only')
  await expect(checkout).toBeDisabled() // what isn't sold any more is the visitor's to take out
  await page.getByRole('button', { name: 'Remove SKU-77' }).click()
  await expect(checkout).toBeEnabled()
  await checkout.click()
  await expect(page).toHaveURL(/#\/checkout$/)
})

test('something sold out can be seen but not added', async ({ page, shop }) => {
  await shop.setStock({ 'SKU-10': 0 })
  await page.goto('shop/')
  await expect(card(page, 'Desk Mat')).toContainText('Sold out')
  await expect(card(page, 'Desk Mat').getByRole('button')).toHaveCount(0)
  await card(page, 'Desk Mat').getByRole('link').click()
  await expect(page.getByRole('button', { name: 'Sold out' })).toBeDisabled()
})

test('with the keyboard alone, nobody loses their place', async ({ page }) => {
  await page.goto('shop/')
  const keyboard = card(page, 'Mechanical Keyboard')
  await keyboard.getByRole('button', { name: /^Add/ }).focus()
  await page.keyboard.press('Enter')
  await expect(keyboard.getByRole('button', { name: 'One more' })).toBeFocused()
  await page.keyboard.press('Shift+Tab')
  await page.keyboard.press('Enter')
  await expect(keyboard.getByRole('button', { name: /^Add/ })).toBeFocused()
  await expect(cartCount(page)).toHaveAccessibleName('Cart empty')
})

test('Back leads to the place on the page where the visitor was', async ({ page }) => {
  await page.goto('shop/')
  await expect(cards(page)).toHaveCount(10)
  await page.mouse.move(600, 500)
  await page.mouse.wheel(0, 500)
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(300)
  await card(page, 'Desk Mat').scrollIntoViewIfNeeded() // or the click does it, and nobody knows where the page was then
  const before = await page.evaluate(() => window.scrollY)
  await card(page, 'Desk Mat').getByRole('link').click()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Limited Edition Desk Mat')
  expect(await page.evaluate(() => window.scrollY)).toBe(0)
  await page.getByRole('button', { name: 'Back' }).click()
  await expect(cards(page)).toHaveCount(10)
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(before)
})

test('Back leads there also when the click came right after the scroll', async ({ page }) => {
  await page.goto('shop/')
  const link = card(page, 'Desk Mat').getByRole('link')
  const before = await link.evaluate((element: HTMLElement) => {
    element.scrollIntoView({ block: 'center' })
    element.click() // the browser hasn't reported the scroll yet
    return window.scrollY
  })
  expect(before).toBeGreaterThan(300)
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Limited Edition Desk Mat')
  await page.getByRole('button', { name: 'Back' }).click()
  await expect(cards(page)).toHaveCount(10)
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(before)
})

// The browser scrolls by itself when it goes back: as far as the page allows that is still on the screen. A busy computer
// reports that scroll before the page has changed
test('Back leads there also when the browser has scrolled the old page in between', async ({ page }) => {
  await page.goto('shop/')
  await card(page, 'Desk Mat').scrollIntoViewIfNeeded()
  const before = await page.evaluate(() => window.scrollY)
  expect(before).toBeGreaterThan(300)
  await card(page, 'Desk Mat').getByRole('link').click()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Limited Edition Desk Mat')
  await page.evaluate(() => {
    window.addEventListener('popstate', () => { window.dispatchEvent(new Event('scroll')) }, { once: true }) // comes before "hashchange"
  })
  await page.getByRole('button', { name: 'Back' }).click()
  await expect(cards(page)).toHaveCount(10)
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(before)
})

test('Back on a page opened from a link stays in the shop', async ({ page }) => {
  await page.goto('shop/#/p/SKU-3')
  await page.getByRole('button', { name: 'Back' }).click()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Desk gear, fast')
})

test('two tabs share one cart', async ({ page, context }) => {
  await page.goto('shop/')
  const other = await context.newPage()
  await other.goto('shop/#/cart')
  await card(page, 'Laptop Stand').getByRole('button', { name: /^Add/ }).click()
  await expect(cartLines(other)).toContainText('Laptop Stand')
  await other.getByRole('button', { name: 'Remove Laptop Stand' }).click()
  await expect(cartCount(page)).toHaveAccessibleName('Cart empty')
})

test.describe('the picture on a product\'s page', () => {
  test('turns by dragging, with the buttons and with the arrow keys, 35 degrees at most', async ({ page }) => {
    await page.goto('shop/#/p/SKU-1')
    const picture = page.getByRole('slider', { name: 'Turn the picture of Mechanical Keyboard' })
    const angle = () => picture.getAttribute('aria-valuenow').then(Number)
    await page.getByRole('button', { name: 'Rotate right' }).click()
    expect(await angle()).toBe(10)
    await page.getByRole('button', { name: 'Rotate left' }).click()
    await page.getByRole('button', { name: 'Rotate left' }).click()
    expect(await angle()).toBe(-10)
    await picture.focus()
    for (let press = 0; press < 6; press++) await page.keyboard.press('ArrowRight')
    expect(await angle()).toBe(35)
    await expect(picture).toHaveAttribute('aria-valuetext', 'Turned 35 degrees to the right')

    const box = await picture.boundingBox()
    if (box === null) throw new Error('no picture')
    await expect(page.getByText('Drag to turn')).toBeVisible()
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2)
    await page.mouse.down()
    await page.mouse.move(box.x + box.width / 2 - 100, box.y + box.height / 2, { steps: 5 })
    await page.mouse.up()
    expect(await angle()).toBe(10)
    await page.mouse.move(box.x, box.y) // let go: the picture no longer follows
    expect(await angle()).toBe(10)
    await expect(page.getByText('Drag to turn')).toBeHidden()
  })

  test.describe('for someone who wants less motion', () => {
    test.use(LESS_MOTION)
    test('changes at once and never moves', async ({ page }) => {
      await page.goto('shop/#/p/SKU-1')
      await expect(page.getByText('Drag to turn')).toBeHidden()
      const picture = page.getByRole('slider')
      await page.getByRole('button', { name: 'Rotate right' }).click()
      await expect(picture).toHaveAttribute('aria-valuenow', '10')
      expect(await page.evaluate(() => document.getAnimations().length)).toBe(0)
      const box = await picture.boundingBox()
      if (box === null) throw new Error('no picture')
      await page.mouse.move(box.x + 50, box.y + 50)
      await page.mouse.down()
      await page.mouse.move(box.x + 200, box.y + 50, { steps: 5 })
      await page.mouse.up()
      await expect(picture).toHaveAttribute('aria-valuenow', '10')
    })
  })
})

test.describe('on a phone', () => {
  test.use({ viewport: { width: 360, height: 740 } })

  test('a bar leads to the cart as long as something is in it', async ({ page }) => {
    await page.goto('shop/')
    const bar = page.getByRole('link', { name: /View cart/ })
    await expect(bar).toBeHidden()
    await card(page, 'Wireless Mouse').getByRole('button').click()
    await expect(bar).toHaveText('1 item · $29.99View cart')
    await bar.click()
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Your cart')
    await expect(bar).toBeHidden()
  })

  test('the search box leaves while scrolling down and comes back while scrolling up', async ({ page }) => {
    await page.goto('shop/')
    await expect(cards(page)).toHaveCount(10)
    const box = page.getByRole('searchbox')
    await expect(box).toBeInViewport({ ratio: 1 })
    await page.mouse.move(180, 400)
    await page.mouse.wheel(0, 700)
    await expect(box).not.toBeInViewport()
    await page.mouse.wheel(0, -120)
    await expect(box).toBeInViewport({ ratio: 1 })
    await page.mouse.wheel(0, 300)
    await expect(box).not.toBeInViewport()
    await box.focus() // with the Tab key: nobody types into a box they can't see
    await expect(box).toBeInViewport({ ratio: 1 })
  })

  test('"Search" in the bottom bar puts the cursor in the search box', async ({ page }) => {
    await page.goto('shop/#/orders')
    await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Search' }).click()
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('All products')
    await expect(page.getByRole('searchbox')).toBeFocused()
    await page.keyboard.type('mouse')
    await expect(cards(page)).toHaveCount(1)
  })
})

test.describe('the live shop', () => {
  test.skip(() => test.info().project.name !== 'live', 'the demo has its products inside: nothing to wait for, nothing to fail')
  const list = { content: rows({}), page: 0, size: 100, totalElements: 10, totalPages: 1 }

  test('shows where the products will be, then the products', async ({ page, shop }) => {
    let answer = (): void => undefined
    const asked = new Promise<void>((resolve) => { answer = resolve })
    shop.answerProductsWith(async (route) => {
      await asked
      await route.fulfill({ json: list })
    })
    await page.goto('shop/')
    await expect(page.getByText('Loading products…')).toBeAttached()
    await expect(cards(page)).toHaveCount(0)
    answer()
    await expect(cards(page)).toHaveCount(10)
  })

  for (const { address, title } of [
    { address: 'shop/', title: "We couldn't load products." },
    { address: 'shop/#/search?q=key', title: "We couldn't load products." },
    { address: 'shop/#/p/SKU-1', title: "We couldn't load this product." },
    { address: 'shop/#/cart', title: "We couldn't check your items." },
  ]) {
    test(`says so when the products can't be read, and tries again: ${address}`, async ({ page, shop }) => {
      let broken = true
      await shop.fillCart({ 'SKU-1': 1 })
      shop.answerProductsWith((route) =>
        broken ? route.fulfill({ status: 500 }) : route.fulfill({ json: route.request().url().endsWith('/SKU-1') ? list.content[0] : list }),
      )
      await page.goto(address)
      await expect(page.getByRole('alert')).toContainText(title, { timeout: 10_000 }) // after three more tries
      await expect(away(page)).toHaveCount(0) // there was an answer, though a bad one
      broken = false
      await page.getByRole('button', { name: 'Try again' }).click()
      await expect(page.getByRole('alert')).toBeHidden()
      await expect(page.locator('main')).toContainText('Mechanical Keyboard')
    })
  }

  for (const { name, nobody } of [
    { name: 'there is no answer', nobody: (route: Route) => route.abort() },
    { name: 'there is no gateway behind the address', nobody: (route: Route) => route.fulfill({ status: 502 }) },
    { name: 'the gateway finds nobody behind it', nobody: (route: Route) => route.fulfill({ status: 503 }) },
    { name: 'the gateway waits in vain', nobody: (route: Route) => route.fulfill({ status: 504 }) },
  ]) {
    test(`says on every page that it can't be reached when ${name}, and shows no product it doesn't have`, async ({ page, shop }) => {
      shop.answerProductsWith(nobody)
      await page.goto('shop/')
      await expect(away(page)).toBeVisible({ timeout: 10_000 }) // after three more tries
      await expect(cards(page)).toHaveCount(0)
      const words = await wordsOf(page)
      expect(PRODUCTS.filter((product) => words.includes(product.name))).toEqual([])
      await page.locator('header').getByRole('link', { name: 'My orders' }).click()
      await expect(page.getByText('No orders yet.')).toBeVisible()
      await expect(away(page)).toBeVisible()
      shop.answerProductsWith((route) => route.fulfill({ json: list }))
      await page.getByRole('button', { name: 'Try again' }).click()
      await expect(away(page)).toHaveCount(0)
      await page.goBack()
      await expect(cards(page)).toHaveCount(10)
    })
  }

  test('keeps the products it has when nobody answers any more, and says so', async ({ page, shop }) => {
    await shop.fillCart({ 'SKU-1': 1 })
    await page.goto('shop/')
    await expect(cards(page)).toHaveCount(10)
    shop.answerProductsWith((route) => route.abort())
    await cartCount(page).click() // the cart asks whether its items are still there
    await expect(away(page)).toBeVisible({ timeout: 10_000 })
    await expect(cartLines(page)).toContainText('Mechanical Keyboard')
    await page.getByRole('button', { name: 'Try again' }).click()
    await expect(page.getByRole('button', { name: 'Trying…' })).toBeDisabled()
    shop.answerProductsWith((route) => route.fulfill({ json: list }))
    await expect(away(page)).toHaveCount(0, { timeout: 10_000 })
  })

  test('shows what others have bought: within 30 seconds, and at once on coming back to the tab', async ({ page, shop }) => {
    const asked = () => shop.requests.filter(({ path }) => path === '/api/products').length
    const tab = (is: 'visible' | 'hidden') =>
      page.evaluate((state) => {
        Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => state })
        document.dispatchEvent(new Event('visibilitychange'))
      }, is)
    await page.clock.install()
    await page.goto('shop/')
    await expect(cards(page)).toHaveCount(10)
    await expect(card(page, 'Wireless Mouse')).not.toContainText('left')
    await shop.setStock({ 'SKU-2': 3 })
    await page.clock.runFor(31_000)
    await expect(card(page, 'Wireless Mouse')).toContainText('Only 3 left')

    await tab('hidden')
    await shop.setStock({ 'SKU-2': 0 })
    const before = asked()
    await page.clock.runFor(120_000)
    expect(asked()).toBe(before) // nobody is looking
    await tab('visible')
    await expect(card(page, 'Wireless Mouse')).toContainText('Sold out', { timeout: 2000 })
  })

  test('asks for the products once, however many parts of it want them', async ({ page, shop }) => {
    await shop.fillCart({ 'SKU-1': 1 })
    const asked: string[] = []
    page.on('request', (request) => { if (request.url().includes('/api/products')) asked.push(request.url()) })
    await page.goto('shop/#/cart')
    await expect(cartLines(page)).toContainText('Mechanical Keyboard')
    expect(asked).toHaveLength(1)
  })

  test('says so when there is nothing to sell', async ({ page, shop }) => {
    shop.answerProductsWith((route) => route.fulfill({ json: { content: [], page: 0, size: 100, totalElements: 0, totalPages: 0 } }))
    await page.goto('shop/')
    await expect(page.getByRole('alert')).toContainText('No products are available right now.')
  })

  test('has no pretend products in its files', async ({ page, request }) => {
    await page.goto('shop/')
    const scripts = await page.evaluate(() => performance.getEntriesByType('resource').map(({ name }) => name).filter((name) => name.endsWith('.js')))
    expect(scripts.length).toBeGreaterThan(1)
    for (const script of scripts) {
      const text = await (await request.get(script)).text()
      expect(PRODUCTS.filter(({ name }) => text.includes(name)).map(({ name }) => `${name} in ${script}`)).toEqual([])
    }
  })
})
