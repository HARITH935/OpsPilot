import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import type { BrowserContext, Locator } from '@playwright/test'
import { ORDERING_TROUBLE } from '../src/shop/texts'
import { accessibilityProblems, card, expect, sayYes, steps, test, type Page } from './shop'

// The two apps as they are published, at one address and each in a tab of its own: the whole story, from the first
// order to the last one, with the real OpsPilot. Its replay takes half a minute; the tests turn the clock.
const REPLAY_LINE = "OpsPilot's investigation is a replay of a recording from a real test run, shown faster than it happened. It is not live analysis."
const FIRST_LOOK = '7a841ce4-554c-4005-997d-79836a383788'

const banner = (shop: Page) => shop.getByRole('status').filter({ hasText: ORDERING_TROUBLE })
const chip = (front: Page) => front.getByRole('region', { name: 'OpsPilot', exact: true }).getByText(/^Fault: /)
const news = (opspilot: Page) => opspilot.getByRole('list', { name: 'Newest first' }).getByRole('listitem')
const yes = (opspilot: Page, name: string) => opspilot.getByRole('button', { name, exact: true })
const no = (opspilot: Page) => opspilot.getByRole('button', { name: 'No, reject it' })
const START = 'Start the replay'

async function newTab(context: BrowserContext, link: Locator): Promise<Page> {
  const [tab] = await Promise.all([context.waitForEvent('page'), link.click()])
  return tab
}

async function order(shop: Page): Promise<void> {
  await shop.goto('shop/')
  await card(shop, 'Mechanical Keyboard').getByRole('button', { name: /^Add/ }).click()
  await shop.goto('shop/#/checkout')
  await shop.getByRole('button', { name: 'Place pretend order' }).click()
}
const accepted = (shop: Page) => expect(shop).toHaveURL(/#\/orders\/[0-9a-f]{32}$/)

test.beforeEach(async ({ context }) => {
  await context.clock.install()
})

test('customers order, a release breaks it, OpsPilot is wrong and then right, and customers order again', async ({ page: front, context, baseURL }) => {
  const elsewhere: string[] = []
  context.on('request', (request) => {
    if (!request.url().startsWith(baseURL ?? '?')) elsewhere.push(request.url())
  })
  await front.goto('')
  const shop = await newTab(context, front.getByRole('link', { name: 'Open the shop' }))
  const opspilot = await newTab(context, front.getByRole('link', { name: 'Open OpsPilot' }))
  await expect(opspilot.getByText(REPLAY_LINE)).toBeVisible()

  await order(shop)
  await accepted(shop)
  await context.clock.runFor(6000)
  await expect(shop.getByRole('heading', { name: 'Order confirmed.' })).toBeVisible()
  await expect(news(opspilot)).toHaveText([/^Order confirmed\$89\.99/, /^Order placed1 item/])

  await opspilot.getByRole('button', { name: START }).click()
  await expect(chip(front)).toHaveText(/^Fault: active since/, { timeout: 1000 })
  await expect(opspilot.getByRole('heading', { name: 'A new version of the order service goes out' })).toBeVisible()

  await order(shop)
  await expect(shop.getByRole('alert')).toContainText("We couldn't place your order.")
  await expect(banner(shop)).toBeVisible()
  await shop.getByRole('button', { name: 'Try again' }).click()
  await accepted(shop)
  await expect(opspilot.getByText('Since the bad version went out: 2 tried, 1 failed.')).toBeVisible()
  await expect(news(opspilot).filter({ hasText: 'Order failed' })).toHaveCount(1)

  // The first answer is wrong. Its other button explains why nothing happens, and nothing does
  await context.clock.runFor(12_000)
  await expect(opspilot.getByRole('heading', { name: 'Its answer: a bug in the code' })).toBeVisible()
  await expect(opspilot.getByText('seen, not used')).toHaveCount(2)
  await yes(opspilot, 'Yes, write the fix').click()
  await expect(opspilot.getByText('In the test run the answer was no. The replay can only go on the way it really went.')).toBeVisible()
  await context.clock.runFor(60_000)
  await expect(opspilot.getByRole('heading', { name: /a bad release$/ })).toHaveCount(1) // the page's own title
  await no(opspilot).click()
  await expect(opspilot.getByRole('heading', { name: 'You say no, as in the test run' })).toBeFocused()

  // The second is right, and the same goes for its other button
  await context.clock.runFor(12_000)
  await expect(opspilot.getByRole('heading', { name: 'Its answer: a bad release' })).toBeVisible()
  await expect(opspilot.getByText('seen, not used')).toHaveCount(2) // still only the first one's
  await no(opspilot).click()
  await expect(opspilot.getByText('In the test run the answer was yes. The replay can only go on the way it really went.')).toBeVisible()
  await expect(chip(front)).toHaveText(/^Fault: active since/)
  await yes(opspilot, 'Yes, go back').click()
  await context.clock.runFor(2000)
  await expect(chip(front)).toHaveText('Fault: none', { timeout: 1000 })
  await expect(banner(shop)).toHaveCount(0)
  await context.clock.runFor(4000)
  await expect(opspilot.getByRole('heading', { name: 'The shop is healthy again' })).toBeVisible()
  await expect(opspilot.getByRole('listitem').getByText(/^\d\d:\d\d:\d\d$/)).toHaveText(['10:49:08', '10:50:17', '10:50:56', '10:51:08', '10:55:32', '10:55:52', '10:56:08', '10:56:16', '11:01:16'])

  await order(shop)
  await accepted(shop)
  await expect(banner(shop)).toHaveCount(0)
  expect(elsewhere).toEqual([])
})

test('the tour leads through the whole story, in both apps', async ({ page: front, context }) => {
  const tour = (tab: Page) => tab.getByRole('complementary', { name: 'Tour' })
  const isAt = async (step: number) => { for (const tab of [front, shop]) await expect(tour(tab)).toContainText(`Step ${String(step)} of 6`) }
  await front.goto('')
  await front.getByRole('button', { name: 'Take the tour' }).click()
  const shop = await newTab(context, tour(front).getByRole('link', { name: 'Open the shop' }))
  await isAt(1)
  await order(shop)
  await accepted(shop)
  await expect(steps(shop).first()).toContainText('Sent to OpsPilotWaiting for OpsPilot')
  await context.clock.runFor(6000)
  await isAt(2)

  const opspilot = await newTab(context, tour(shop).getByRole('link', { name: 'Open OpsPilot' }))
  for (const step of [steps(shop).first(), steps(shop).last()]) await expect(step).toContainText(/Sent to OpsPilotSeen by OpsPilot, \d+:\d\d:\d\d [AP]M/)
  await shop.getByRole('link', { name: 'See this in OpsPilot' }).click() // in the tab that is open already
  await expect(opspilot).toHaveURL(new RegExp(`/opspilot/\\?order=${String(shop.url().split('/').at(-1))}`))
  await expect(opspilot.locator('[aria-current]').filter({ hasText: /^Order (placed|confirmed)/ })).toHaveCount(2)

  await opspilot.getByRole('button', { name: START }).click()
  await isAt(3)
  await order(shop)
  await expect(shop.getByRole('alert')).toContainText("We couldn't place your order.")
  await isAt(4)
  await shop.getByRole('button', { name: 'Try again' }).click()
  await accepted(shop)
  await isAt(5)
  for (const tab of [shop, front, opspilot]) await tab.reload()
  await isAt(5)
  await context.clock.runFor(12_000)
  await no(opspilot).click()
  await context.clock.runFor(12_000)
  await isAt(5) // the first answer repairs nothing
  await yes(opspilot, 'Yes, go back').click()
  await context.clock.runFor(2000)
  await isAt(6)
  await order(shop)
  await accepted(shop)
  await context.clock.runFor(6000)
  for (const tab of [front, shop]) await expect(tour(tab)).toContainText(/That was the whole story\.3 orders, 1 failed, fixed at \d+:\d\d:\d\d [AP]M\./)

  // The front page has it all in one picture, with the times OpsPilot wrote down
  const clock = (iso: string) => new Intl.DateTimeFormat('en-US', { hour: 'numeric', minute: '2-digit', second: '2-digit' }).format(new Date(iso))
  const { startedAt, since } = await front.evaluate(() => JSON.parse(localStorage.getItem('dbk.fault') ?? '{}') as { startedAt: string; since: string })
  await expect(front.getByRole('img', { name: `Failed or cancelled: 1. Fault started: ${clock(startedAt)}. Fixed: ${clock(since)}.` })).toBeVisible()
})

test('OpsPilot opened late still hears of every order, once', async ({ page: shop, context }) => {
  for (let count = 0; count < 3; count += 1) {
    await order(shop)
    await accepted(shop)
    await context.clock.runFor(6000)
    await expect(shop.getByRole('heading', { name: 'Order confirmed.' })).toBeVisible()
  }
  const opspilot = await context.newPage()
  await opspilot.goto('opspilot/')
  const each = [/^Order confirmed/, /^Order placed/]
  await expect(news(opspilot)).toHaveText([...each, ...each, ...each])
})

test('the shop has its trouble as long as the replay is open, and not much longer', async ({ page: front, context }) => {
  await front.goto('')
  const opspilot = await context.newPage()
  await opspilot.goto('opspilot/')
  await opspilot.getByRole('button', { name: START }).click()
  await opspilot.goto('opspilot/#/evals') // reading something else there is still OpsPilot being open
  for (let minute = 0; minute < 12; minute += 1) await context.clock.runFor(60_000)
  await expect(chip(front)).toHaveText(/^Fault: active since/)
  await opspilot.close()
  await context.clock.runFor(3 * 60_000)
  await expect(chip(front)).toHaveText(/^Fault: active since/)
  await context.clock.runFor(2 * 60_000)
  await expect(chip(front)).toHaveText('Fault: none')
})

test('a reload goes on where the replay was, and "Stop the replay" ends the trouble', async ({ page: front, context }) => {
  await front.goto('')
  const opspilot = await context.newPage()
  await opspilot.goto('opspilot/')
  await opspilot.getByRole('button', { name: START }).click()
  await context.clock.runFor(12_000)
  await no(opspilot).click()
  await opspilot.reload()
  await expect(opspilot.getByRole('heading', { name: 'You say no, as in the test run' })).toBeVisible()
  await expect(chip(front)).toHaveText(/^Fault: active since/)
  await opspilot.getByRole('button', { name: 'Stop the replay' }).click()
  await expect(opspilot.getByRole('button', { name: START })).toBeVisible()
  await expect(chip(front)).toHaveText('Fault: none')
})

test('"Reset demo data" on the front page ends the replay in the other tab too', async ({ page: front, context }) => {
  await front.goto('')
  const opspilot = await context.newPage()
  await opspilot.goto('opspilot/')
  await opspilot.getByRole('button', { name: START }).click()
  await expect(chip(front)).toHaveText(/^Fault: active since/)
  await front.getByRole('button', { name: 'Reset demo data' }).click()
  await sayYes(front, 'Reset demo data')
  await expect(opspilot.getByRole('button', { name: START })).toBeVisible()
  await expect(chip(front)).toHaveText('Fault: none')
})

test("the links to OpsPilot's pages lead there, the old ones too", async ({ page, context }) => {
  await page.goto(`#/incidents/${FIRST_LOOK}`) // as it was before the shop came
  await expect(page).toHaveURL(new RegExp(`/opspilot/#/incidents/${FIRST_LOOK}$`))
  await expect(page.getByRole('region', { name: 'What really happened' })).toContainText('Bad deploy')

  const front = await context.newPage()
  await front.goto('')
  const line = await front.getByText(/In its last test it found the right cause in/).textContent()
  const [, right, of] = /in (\d+) of (\d+) faults/.exec(line ?? '') ?? []
  const results = await newTab(context, front.getByRole('link', { name: 'See all results' }))
  await expect(results.getByRole('heading', { level: 1 })).toHaveText('Evals')
  await expect(results.locator('main')).toContainText(new RegExp(`${String(right)}\\s*(of|/)\\s*${String(of)}`))
})

test('a browser that keeps nothing is told so', async ({ page, context }) => {
  await context.addInitScript(() => {
    Object.defineProperty(window, 'localStorage', { get: () => { throw new DOMException('blocked', 'SecurityError') } })
  })
  await page.goto('opspilot/')
  await page.getByRole('button', { name: START }).click()
  await expect(page.getByRole('alert')).toHaveText("Your browser blocks storage, so the demo can't run here.")
})

for (const { device, width, height } of [
  { device: 'a laptop', width: 1280, height: 800 },
  { device: 'a phone', width: 360, height: 740 },
]) {
  test.describe(`on ${device}`, () => {
    test.use({ viewport: { width, height }, contextOptions: { reducedMotion: 'reduce' } })

    test('everybody can use the replay, and it keeps the newest step in sight', async ({ page, context }) => {
      const check = async () => {
        expect(await accessibilityProblems(page)).toEqual([])
        expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0)
      }
      await page.goto('opspilot/')
      await expect(page.getByRole('button', { name: START })).toBeInViewport({ ratio: 1 })
      await check()
      await page.getByRole('button', { name: START }).press('Enter')
      await context.clock.runFor(12_000)
      await expect(no(page)).toBeInViewport({ ratio: 1 })
      await check()
      await no(page).press('Enter')
      await context.clock.runFor(12_000)
      await expect(yes(page, 'Yes, go back')).toBeInViewport({ ratio: 1 })
      await yes(page, 'Yes, go back').press('Enter')
      await context.clock.runFor(6000)
      await expect(page.getByRole('button', { name: 'Play it again' })).toBeInViewport({ ratio: 1 })
      await check()
    })

    test("OpsPilot's other pages are as easy to use in the look they have here", async ({ page }) => {
      const missing: string[] = []
      page.on('response', (response) => {
        if (response.status() >= 400) missing.push(response.url())
      })
      for (const [address, title] of [['overview', 'Overview'], ['incidents', 'Incidents'], [`incidents/${FIRST_LOOK}`, 'Incident'], ['chaos-lab', 'Chaos Lab'], ['evals', 'Evals'], ['architecture', 'Architecture']] as const) {
        await page.goto(`opspilot/#/${address}`)
        await expect(page.getByRole('heading', { level: 1 })).toHaveText(title)
        await expect(page.getByText(/^Loading/)).toHaveCount(0)
        expect(await accessibilityProblems(page), address).toEqual([])
        expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), address).toBe(0)
      }
      expect(missing).toEqual([])
    })
  })
}

// A switched-off button or "needs a login" looks like a broken page here: there is no cluster and no login behind it
test('OpsPilot offers nothing that can only work on the cluster', async ({ page }) => {
  await page.goto('opspilot/#/chaos-lab')
  await expect(page.getByRole('button', { name: 'Replay it' })).toHaveCount(8)
  await expect(page.getByRole('link', { name: 'See it working' })).toHaveAttribute('href', /\/0040-the-live-lab\.md#the-proof$/)
  await expect(page.getByText('Break it yourself')).toHaveCount(0)
  await page.goto('opspilot/#/overview')
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Overview')
  await expect(page.getByText(/^Loading/)).toHaveCount(0)
  await expect(page.getByText(/needs an? .*login/)).toHaveCount(0)
})

test('every fact of the replay is in the recording', async ({ page, context }) => {
  const recording = readFileSync(join(import.meta.dirname, '../../dashboard/public/recorded/incidents.json'), 'utf8')
  const { incidents } = JSON.parse(recording) as { incidents: { evidence: { summary: string }[]; timeline: { summary: string }[] }[] }
  const recorded = incidents.flatMap(({ evidence, timeline }) => [...evidence, ...timeline].map(({ summary }) => summary))
  await page.goto('opspilot/')
  await page.getByRole('button', { name: START }).click()
  await context.clock.runFor(12_000)
  await page.getByText('The same lines as they were recorded').click()
  const lines = await page.locator('details li').allTextContents()
  expect(lines).toHaveLength(4)
  for (const line of lines) expect(recorded).toContain(line)
  const quote = (await page.locator('blockquote').textContent())?.replace(/[“”]/g, '') ?? '?'
  expect(recorded.some((summary) => summary.includes(quote))).toBe(true)
})
