import { accessibilityProblems, card, cards, cartCount, cartLines, expect, steps, test, type Page, type Route } from './shop'

// What the shop shows by moving, and that it says the same without: the slides on Home, the desk mat's dots, the parcel,
// the opening. And a visitor who has only a keyboard, or a phone
const isDemo = () => test.info().project.name === 'demo'
const placeOrder = (page: Page) => page.getByRole('button', { name: /^Place (pretend )?order$/ })
const placed = (page: Page) => expect(page).toHaveURL(/#\/orders\/[0-9a-f-]{32,36}$/)
const confirmed = (page: Page) => page.getByRole('heading', { name: 'Order confirmed.' })

// The live backend with an order that stays under way
function neverFinished(route: Route): Promise<void> {
  const now = new Date().toISOString()
  const order = { id: 'a1b2c3d4a1b2c3d4a1b2c3d4a1b2c3d4', status: 'PENDING', totalAmount: null, cancelReason: null, items: [{ sku: 'SKU-2', qty: 1 }], createdAt: now, updatedAt: now }
  return route.request().method() === 'POST' ? route.fulfill({ status: 202, json: { orderId: order.id, status: order.status } }) : route.fulfill({ json: order })
}

test.describe('the slides on Home', () => {
  const slides = (page: Page) => page.getByRole('region', { name: 'In the shop now' })
  const shown = (page: Page) => page.locator('[data-slide]').evaluateAll((dots: HTMLElement[]) => dots.findIndex(({ dataset }) => dataset.slide === 'shown'))
  const isShown = (page: Page, slide: number) => expect.poll(() => shown(page)).toBe(slide)
  // And no other one is on its way: a slide needs about a third of a second to come in
  const stays = async (page: Page, slide: number) => {
    await page.waitForTimeout(600)
    expect(await shown(page)).toBe(slide)
  }
  const NEARLY = 5500 // ms, of the six seconds a slide has
  const THE_REST = 1000

  test.beforeEach(async ({ page }) => {
    await page.clock.install()
    await page.goto('shop/')
    await expect(cards(page)).toHaveCount(10)
    await page.mouse.move(640, 700)
    await page.clock.pauseAt(Date.now() + 1000) // from here on, only the test turns it
  })

  test('go on every six seconds, and from the last to the first', async ({ page }) => {
    await isShown(page, 0)
    await page.clock.runFor(NEARLY + THE_REST)
    await isShown(page, 1)
    for (const next of [2, 0, 1]) {
      await page.clock.runFor(NEARLY)
      await stays(page, (next + 2) % 3)
      await page.clock.runFor(THE_REST)
      await isShown(page, next)
    }
  })

  test('wait while the mouse or the focus is on them', async ({ page }) => {
    await slides(page).hover()
    await page.clock.runFor(20_000)
    await stays(page, 0)
    await page.mouse.move(640, 700)
    await page.clock.runFor(NEARLY + THE_REST)
    await isShown(page, 1)

    await slides(page).getByRole('button', { name: 'Next slide' }).focus()
    await page.clock.runFor(20_000)
    await stays(page, 1)
    await page.getByRole('searchbox').focus()
    await page.clock.runFor(NEARLY + THE_REST)
    await isShown(page, 2)
  })

  test('stay where the visitor puts them, until they may run again', async ({ page }) => {
    await slides(page).getByRole('button', { name: 'Previous slide' }).click()
    await isShown(page, 2)
    await slides(page).getByRole('button', { name: 'Next slide' }).click()
    await isShown(page, 0)
    await slides(page).getByRole('button', { name: 'Next slide' }).click()
    await isShown(page, 1)
    await page.mouse.move(640, 700)
    await page.getByRole('searchbox').focus()
    await page.clock.runFor(20_000)
    await stays(page, 1)

    await slides(page).getByRole('button', { name: 'Let the slides run' }).press('Enter') // and that is so with the focus on it
    await page.clock.runFor(NEARLY + THE_REST)
    await isShown(page, 2)
    await slides(page).getByRole('button', { name: 'Stop the slides' }).press('Enter')
    await page.getByRole('searchbox').focus()
    await page.clock.runFor(20_000)
    await stays(page, 2)
  })

  test('stop for a finger, and show the slide of the link that gets the focus', async ({ page }) => {
    await slides(page).getByRole('link', { name: 'See the desk mat' }).focus()
    await isShown(page, 1)
    await slides(page).getByRole('link', { name: 'See how it works' }).focus()
    await isShown(page, 2)
    await page.getByRole('searchbox').focus()
    await expect(slides(page).getByRole('button', { name: 'Stop the slides' })).toBeVisible()
    await slides(page).getByRole('heading', { name: 'How this demo works' }).click()
    await expect(slides(page).getByRole('button', { name: 'Let the slides run' })).toBeVisible()
  })
})

test('the desk mat has a dot for every piece that is left, and loses one when somebody orders it', async ({ page, context, shop }) => {
  const mat = page.getByRole('group', { name: '2 of 3' })
  const left = mat.locator('[data-unit=left]')
  await shop.fillCart({ 'SKU-10': 1 })
  await page.goto('shop/')
  await expect(mat).toContainText('Only 3 left')
  await expect(left).toHaveCount(3)
  if (!isDemo()) return // the live shop asks for the products again every 30 seconds; nobody tells it of other orders

  const customer = await context.newPage()
  await customer.goto('shop/#/checkout')
  await placeOrder(customer).click()
  await placed(customer)
  await expect(mat).toContainText('Only 2 left')
  await expect(left).toHaveCount(2)
  await expect(mat.locator('[data-unit=gone]')).toHaveCount(1)
  await expect(confirmed(customer)).toBeVisible()
  await expect(left).toHaveCount(2)
})

for (const [stock, says, dots] of [
  [0, 'Sold out', 0],
  [12, '12 left', 12],
  [13, '13 left', 0], // too many to count
] as const) {
  test(`the desk mat with ${String(stock)} left`, async ({ page, shop }) => {
    await shop.setStock({ 'SKU-10': stock })
    await page.goto('shop/')
    const mat = page.getByRole('group', { name: '2 of 3' })
    await expect(mat).toContainText(says)
    await expect(mat).not.toContainText('Only')
    await expect(mat.locator('[data-unit=left]')).toHaveCount(dots)
  })
}

test.describe('the opening', () => {
  // When the mark came and when it went, in ms of the page's own time
  const watchTheMark = (page: Page) =>
    page.addInitScript(() => {
      const mark = { came: -1, went: -1 }
      Object.assign(window, { mark })
      new MutationObserver(() => {
        const isThere = document.getElementById('loader') !== null
        if (isThere && mark.came < 0) mark.came = performance.now()
        if (!isThere && mark.came >= 0 && mark.went < 0) mark.went = performance.now()
      }).observe(document, { childList: true, subtree: true })
    })
  const mark = (page: Page) => page.evaluate(() => (window as unknown as { mark: { came: number; went: number } }).mark)

  test('draws the mark once per visit, and soon makes room for the shop', async ({ page }) => {
    await watchTheMark(page)
    await page.goto('shop/')
    await expect(page.locator('#loader')).toHaveCount(0)
    const first = await mark(page)
    expect(first.went - first.came).toBeGreaterThan(600)
    expect(first.went - first.came).toBeLessThan(3000)
    await page.reload()
    expect(await page.locator('#loader').count()).toBe(0) // it went before the page had finished loading
    await expect(cards(page)).toHaveCount(10)
  })

  test('never stands in the way, and goes also when no animation ever ends', async ({ page }) => {
    await page.addInitScript(() => {
      Object.defineProperty(Animation.prototype, 'finished', { get: () => new Promise(() => undefined) })
    })
    await page.goto('shop/')
    await card(page, 'Wireless Mouse').getByRole('button', { name: /^Add/ }).click()
    await expect(cartCount(page)).toHaveAccessibleName('Cart 1 item')
    await expect(page.locator('#loader')).toHaveCount(0)
  })
})

test.describe('movement', () => {
  // Everything that moves on a page: by GSAP (it writes styles, or the shape of a drawing again and again), by CSS, or by
  // the browser's own animations. Not the little messages: they belong to a library, which writes styles for other reasons
  const watchForMovement = async (page: Page): Promise<Set<string>> => {
    const moved = new Set<string>()
    await page.exposeFunction('itMoved', (what: string) => moved.add(what))
    await page.addInitScript(() => {
      const { itMoved } = window as unknown as { itMoved: (what: string) => void }
      const isMessage = (element: Element) => element.closest('[data-sonner-toaster]') !== null
      const nameOf = (element: Element) => `${element.tagName.toLowerCase()}.${(element.getAttribute('class') ?? '').slice(0, 60)}`
      const redrawn = new Map<Node, number>()
      new MutationObserver((changes) => {
        for (const { target, attributeName } of changes) {
          if (!(target instanceof Element) || isMessage(target)) continue
          const times = (redrawn.get(target) ?? 0) + 1
          if (attributeName !== 'style') redrawn.set(target, times)
          if (attributeName === 'style' || times > 3) itMoved(`${String(attributeName)} of ${nameOf(target)}`) // once or twice is a new state
        }
      }).observe(document, { subtree: true, attributes: true, attributeFilter: ['style', 'points', 'transform', 'd'] })
      for (const type of ['animationstart', 'transitionrun']) {
        document.addEventListener(type, ({ target }) => {
          if (target instanceof Element && !isMessage(target)) itMoved(`${type} of ${nameOf(target)}`)
        }, { capture: true })
      }
      const animate = Object.getOwnPropertyDescriptor(Element.prototype, 'animate')?.value as Element['animate']
      Element.prototype.animate = function (...how) {
        itMoved(`animate of ${nameOf(this)}`)
        return animate.apply(this, how)
      }
    })
    return moved
  }

  // Through everything that would move: the two front pages from top to bottom, a card, the cart, an order to its end
  async function lookAround(page: Page): Promise<void> {
    const down = async () => {
      for (let screen = 0; screen < 4; screen += 1) {
        await page.mouse.wheel(0, 600)
        await page.waitForTimeout(80)
      }
    }
    await page.goto('')
    await page.mouse.move(600, 200)
    await page.mouse.move(700, 240, { steps: 3 })
    await down()
    await page.goto('shop/')
    await expect(cards(page)).toHaveCount(10)
    await page.mouse.move(700, 240, { steps: 3 })
    await card(page, 'Wireless Mouse').hover()
    await page.mouse.move(690, 500, { steps: 3 })
    await card(page, 'Wireless Mouse').getByRole('button', { name: /^Add/ }).click()
    await expect(cartCount(page)).toHaveAccessibleName('Cart 1 item')
    await cartCount(page).click()
    await page.getByRole('button', { name: 'Checkout' }).click()
    await placeOrder(page).click()
    await expect(confirmed(page)).toBeVisible({ timeout: 10_000 })
  }

  const DESK = { pieces: 6, still: 'none' }
  const deskOf = (page: Page) =>
    page.locator('[data-reach]').evaluateAll((pieces: SVGElement[]) => ({
      pieces: pieces.filter((piece) => getComputedStyle(piece).opacity === '1').length,
      still: [...new Set(pieces.map((piece) => getComputedStyle(piece).transform))].join(),
    }))

  test('there is some', async ({ page }) => {
    const moved = await watchForMovement(page)
    await lookAround(page)
    const all = [...moved].join('\n')
    // the desk, a headline, the three steps, the drawings that drift, the mark, the loader, a card, the flying dot, the parcel's lid
    const some = [/style of g\.flat-shadow/, /style of span\.block/, /style of li/, /animationstart of svg\.block drift/, /animationstart of path/, /animate of div/, /style of div\.flex flex-col gap-3 rounded-card/, /style of span\.pointer-events-none fixed/]
    for (const what of [...some, /transitionrun/, ...(isDemo() ? [/points of polygon/] : [])]) expect(all).toMatch(what)
  })

  test.describe('for a visitor who wants less of it', () => {
    test.use({ contextOptions: { reducedMotion: 'reduce' } })

    test('there is none, and everything is in its place', async ({ page }) => {
      const moved = await watchForMovement(page)
      await lookAround(page)
      await expect(page.locator('[data-parcel]')).toHaveAttribute('data-parcel', 'step-4')
      await expect(page.locator('[data-parcel] [data-part=badge]')).toBeVisible()
      expect([...moved]).toEqual([])

      await page.goto('shop/')
      expect(await deskOf(page)).toEqual(DESK)
      await page.goto('')
      expect(await deskOf(page)).toEqual(DESK)
      await expect(page.locator('dl dd').first()).toHaveText(/^11$/) // "1" to see and "1" to hear: at its value at once
    })

    test('the slides wait for the visitor, and then change at once', async ({ page }) => {
      await page.clock.install()
      await page.goto('shop/')
      const at = () => page.locator('[data-slide]').evaluateAll((dots: HTMLElement[]) => dots.findIndex(({ dataset }) => dataset.slide === 'shown'))
      await page.mouse.move(640, 700)
      await page.clock.runFor(20_000)
      expect(await at()).toBe(0)
      await expect(page.getByRole('button', { name: /the slides/ })).toHaveCount(0)
      await page.getByRole('button', { name: 'Next slide' }).click()
      await expect.poll(at).toBe(1)
    })
  })

  test('ends with the page it belongs to', async ({ page, shop }) => {
    await page.addInitScript(() => {
      const count = { frames: 0 }
      const real = window.requestAnimationFrame.bind(window)
      window.requestAnimationFrame = (work) => {
        count.frames += 1
        return real(work)
      }
      Object.assign(window, { count })
    })
    // How often the page asks for a next frame in half a second: every running animation does that, and nothing else here
    const frames = async () => {
      const now = () => page.evaluate(() => (window as unknown as { count: { frames: number } }).count.frames)
      const before = await now()
      await page.waitForTimeout(500)
      return (await now()) - before
    }
    await shop.fillCart({ 'SKU-2': 1 })
    await page.goto('shop/')
    await expect(cards(page)).toHaveCount(10)
    await expect.poll(frames, { timeout: 15_000 }).toBe(0)
    await page.mouse.move(600, 200)
    await page.mouse.move(700, 240, { steps: 3 })
    expect(await frames()).toBeGreaterThan(5) // the desk follows the mouse

    if (!isDemo()) {
      shop.answerOrdersWith(neverFinished)
      await page.goto('shop/#/checkout')
      await placeOrder(page).click()
      await placed(page)
      await expect(page.locator('[data-parcel=working]')).toBeVisible()
      await page.waitForTimeout(3000)
      expect(await frames()).toBeGreaterThan(5) // it goes up and down for as long as the order takes
    }
    await page.getByRole('link', { name: 'My orders' }).first().click()
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('My orders')
    await expect.poll(frames, { timeout: 15_000 }).toBe(0)
  })
})

test('an order with the keyboard alone', async ({ page }) => {
  // Presses Tab until the focus is on it, as somebody would who can't use a mouse
  const goTo = async (name: string | RegExp, role: 'button' | 'link' = 'button') => {
    const goal = page.getByRole(role, { name }).first()
    await expect(goal).toBeVisible()
    for (let presses = 0; presses < 90; presses += 1) {
      await page.keyboard.press('Tab')
      if (await goal.evaluate((element) => element === document.activeElement)) return
    }
    throw new Error(`the Tab key never came to ${String(name)}`)
  }
  await page.goto('shop/')
  await expect(cards(page)).toHaveCount(10)
  await goTo('Add Wireless Mouse to the cart')
  await page.keyboard.press('Enter')
  await page.keyboard.press('Space') // the same button is "one more" now
  await expect(cartCount(page)).toHaveAccessibleName('Cart 2 items')
  await goTo(/^Cart 2 items/, 'link')
  await page.keyboard.press('Enter')
  await expect(cartLines(page)).toHaveCount(1)
  await goTo('Checkout')
  await page.keyboard.press('Enter')
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Checkout')
  await goTo(/^Place (pretend )?order$/)
  await page.keyboard.press('Enter')
  await placed(page)
  await expect(confirmed(page)).toBeVisible({ timeout: 10_000 })
  await expect(steps(page).last()).toContainText('Done')
  await goTo('Continue shopping', 'link')
  await page.keyboard.press('Enter')
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Desk gear, fast')
})

// Both are white: where they touch, the buttons lose their edge. With the pause button, which only less motion hides
test('on a phone the buttons of the slides stand clear of the desk in the picture', async ({ page }) => {
  await page.goto('shop/')
  // The desk comes in a little larger than it is, and brushes the buttons on the way: wait until each piece lies in its place
  const places = () => page.locator('[data-reach]').evaluateAll((pieces) => pieces.map((piece) => getComputedStyle(piece).transform))
  await expect.poll(places).toEqual(Array<string>(6).fill('matrix(1, 0, 0, 1, 0, 0)'))
  const buttons = page.getByRole('region', { name: 'In the shop now' }).getByRole('button', { name: 'Previous slide' }).locator('..')
  for (const width of [320, 360, 390, 430, 600]) {
    await page.setViewportSize({ width, height: 740 })
    const drawn = await buttons.evaluate((pill) => {
      const { right, top, bottom } = pill.getBoundingClientRect()
      const beside = [top, (top + bottom) / 2, bottom - 1].flatMap((y) => document.elementsFromPoint(right + 6, y))
      return beside.filter((each) => each instanceof SVGElement && !(each instanceof SVGSVGElement)).length // the whole picture is an empty box
    })
    expect(drawn, `at ${String(width)} px`).toBe(0)
  }
})

test.describe('on a phone', () => {
  test.use({ viewport: { width: 360, height: 740 }, contextOptions: { reducedMotion: 'reduce' } })

  test('Home has the slides, the categories, the products and the way to the cart, in that order', async ({ page, shop }) => {
    await shop.fillCart({ 'SKU-2': 1 })
    await page.goto('shop/')
    await expect(cards(page)).toHaveCount(10)
    const parts = [page.getByRole('region', { name: 'In the shop now' }), page.locator('main').getByRole('navigation', { name: 'Categories' }), page.getByRole('list', { name: 'Products' })]
    let end = 0
    for (const part of parts) {
      const box = await part.boundingBox()
      expect(box?.y).toBeGreaterThanOrEqual(end)
      end = (box?.y ?? 0) + (box?.height ?? 0)
    }
    const cart = page.getByRole('navigation', { name: 'Your cart' })
    expect(await page.getByRole('list', { name: 'Products' }).evaluate((list, bar) => list.compareDocumentPosition(bar), await cart.elementHandle())).toBe(4) // Node.DOCUMENT_POSITION_FOLLOWING
    for (const down of [0, 900, 9000]) {
      await page.evaluate((y) => { window.scrollTo(0, y) }, down)
      await expect(cart).toBeInViewport({ ratio: 1 })
    }
  })

  test('an order under way fits, on its page and beside the others, and everybody can use it', async ({ page, shop }) => {
    if (!isDemo()) shop.answerOrdersWith(neverFinished)
    await shop.remember('recruiter', true)
    await shop.fillCart({ 'SKU-2': 1 })
    await page.goto('shop/#/checkout')
    await placeOrder(page).click()
    await placed(page)
    const looksGood = async () => {
      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0)
      expect(await accessibilityProblems(page)).toEqual([])
    }
    await expect(page.getByRole('heading', { name: "We're working on your order." })).toBeVisible()
    await looksGood()
    await page.goto('shop/#/')
    await expect(page.getByRole('navigation', { name: 'Your order' })).toBeInViewport({ ratio: 1 })
    await card(page, 'USB').getByRole('button', { name: /^Add/ }).click()
    await expect(page.getByRole('navigation', { name: 'Your cart' })).toBeInViewport({ ratio: 1 })
    await looksGood()
  })
})
