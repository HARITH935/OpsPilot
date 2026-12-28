import { mkdirSync } from 'node:fs'
import { join } from 'node:path'
import { expect, test } from '@playwright/test'

// Every page of the Command Center opens, on a laptop and on a phone (steps 12.8 and 14): its data is live, nothing is
// wider than the screen, every file it asks for is there, and the browser has nothing to complain about: no script that
// failed, and none that our own security headers refuse (server/headers.json).

const RESULTS = process.env.LIVE_RESULTS ?? 'live-results'
const PAGES = ['Overview', 'Incidents', 'Chaos Lab', 'Evals', 'Architecture']
const SCREENS = { laptop: { width: 1280, height: 800 }, phone: { width: 360, height: 740 } }

for (const [device, viewport] of Object.entries(SCREENS)) {
  test(`every page opens on a ${device}`, async ({ browser }) => {
    const page = await browser.newPage({ viewport })
    const complaints: string[] = []
    page.on('pageerror', (error) => complaints.push(error.message))
    page.on('console', (message) => {
      // Chrome also writes "Failed to load resource" for the 401 that /auth/me gives a visitor: files are checked below
      if (message.type() === 'error' && !message.text().startsWith('Failed to load resource')) complaints.push(message.text())
    })
    page.on('response', (response) => {
      if (/\/(assets|recorded)\//.test(response.url()) && !response.ok() && response.status() !== 304) {
        complaints.push(`${response.url()} answered ${String(response.status())}`)
      }
    })

    await page.goto('/')
    mkdirSync(RESULTS, { recursive: true })
    for (const name of PAGES) {
      await page.getByRole('navigation', { name: 'Pages' }).getByRole('link', { name, exact: true }).click()
      await expect(page.getByRole('heading', { level: 1, name, exact: true })).toBeVisible()
      await expect(page.getByText('Loading…')).toHaveCount(0, { timeout: 30_000 })
      if (name === 'Overview' || name === 'Incidents') await expect(page.getByText(/^Live ·/)).toBeVisible() // not the recording
      const sideways = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
      expect(sideways, `pixels that "${name}" is wider than a ${device}`).toBe(0)
      await page.screenshot({ path: join(RESULTS, `page-${name.toLowerCase().replace(' ', '-')}-${device}.png`), fullPage: true })
    }
    expect(complaints).toEqual([])
  })
}
