import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { expect, test, type BrowserContext, type Locator, type Page } from '@playwright/test'

// Phase 12's acceptance, in a real browser (step 12.7, ADR 0040): a visitor breaks the shop and watches OpsPilot find
// out; an admin approves the fix on the page; the shop recovers. Nobody waits by the clock: each step waits for what it
// needs to see, and fails when that doesn't come. The three people are the gateway's demo users. A script stands in for
// the admin: like the lab's own stand-in (chaos/opspilot_chaos/remediation.py) it knows the right answer, approves only
// that plan and rejects every other one.

const MINUTE = 60_000
const RESULTS = process.env.LIVE_RESULTS ?? 'live-results'
const PASSWORD = process.env.DEMO_USERS_PASSWORD ?? 'stand-in'

interface Scenario { id: string; name: string; truthService: string; remediation: string[] }
const scenarios = (JSON.parse(readFileSync(join(import.meta.dirname, '../public/recorded/scenarios.json'), 'utf8')) as { scenarios: Scenario[] }).scenarios
const scenario = (id: string): Scenario => {
  const found = scenarios.find((s) => s.id === id)
  if (!found) throw new Error(`no scenario ${id}`)
  return found
}
const FAULT = scenario(process.env.LIVE_SCENARIO ?? 'C05') // needs a person's yes. The stand-in plays C05's recording
const KILL = scenario('C11') // heals by itself, and is put in through Chaos Mesh

// What the agent's REST read holds, of which this needs a little (agent/app/main.py `public`)
interface Incident {
  incident_id: string
  alerts: { occurred_at: string }[]
  plan: { action: string; target: string } | null
  approval: string | null
}

const report: Record<string, unknown> = { scenario: FAULT.id }
const note = (what: string, value: unknown = new Date().toISOString()): void => {
  report[what] = value
  console.log(`${what}: ${JSON.stringify(value)}`)
  mkdirSync(RESULTS, { recursive: true })
  writeFileSync(join(RESULTS, 'live.json'), JSON.stringify(report, null, 2)) // after every step: a failed run says how far it got
}
let pictures = 0
const picture = async (page: Page, name: string): Promise<void> => {
  pictures += 1
  await page.screenshot({ path: join(RESULTS, `${String(pictures).padStart(2, '0')}-${name}.png`), fullPage: true })
}

// Logs a browser in as one of the demo users: the token goes where the GitHub login puts it. A login lasts 30 minutes and
// this story can take longer, so people log in again before they need it.
async function logIn(context: BrowserContext, name: 'viewer' | 'engineer' | 'admin'): Promise<string> {
  await context.clearCookies() // with the old login's cookie, this write would need the page's XSRF header too (ADR 0022)
  const answer = await context.request.post('/auth/token', { data: { username: name, password: PASSWORD } })
  expect(answer.status(), `login of ${name}`).toBe(200)
  const { access_token: token } = (await answer.json()) as { access_token: string }
  await context.addCookies([{ name: 'opspilot_token', value: token, domain: 'localhost', path: '/', httpOnly: true, sameSite: 'Lax' }])
  return token
}

const cardOf = (page: Page, s: Scenario): Locator =>
  page.getByRole('listitem').filter({ has: page.getByRole('heading', { name: s.name, exact: true }) })
const breakIt = (page: Page, s: Scenario): Locator => cardOf(page, s).getByRole('button', { name: 'Break it yourself' })

// The plan of an incident this fault raised that waits for an answer now, if there is one
async function waitingPlan(admin: Page, since: string): Promise<Incident | null> {
  const list = await admin.request.post('/graphql', { data: { query: '{ incidents(first: 20) { edges { node { id } } } }' } })
  const { data } = (await list.json()) as { data: { incidents: { edges: { node: { id: string } }[] } } }
  for (const { node } of data.incidents.edges) {
    const incident = (await (await admin.request.get(`/api/incidents/${node.id}`)).json()) as Incident
    const raised = incident.alerts.some((a) => Date.parse(a.occurred_at) >= Date.parse(since))
    if (raised && incident.plan !== null && incident.approval === 'pending') return incident
  }
  return null
}

// The next plan to answer. There may be none any more: a fault nobody repairs is taken out again by the lab itself
async function nextPlan(admin: Page, since: string, rejected: string[]): Promise<Incident & { plan: { action: string; target: string } }> {
  for (;;) {
    const found = await waitingPlan(admin, since)
    if (found?.plan) return { ...found, plan: found.plan }
    const { run } = (await (await admin.request.get('/api/chaos')).json()) as { run: { fault_out_at: string | null } }
    if (run.fault_out_at !== null) throw new Error(`The lab took the fault out again before the agent had the right plan. Rejected: ${rejected.join('; ') || 'none'}`)
    await admin.waitForTimeout(5000)
  }
}

test('a visitor breaks the shop, OpsPilot finds out by itself, an admin approves the fix, the shop recovers', async ({ browser }) => {
  await test.step('without a login the button is locked, and the server refuses too', async () => {
    const page = await browser.newPage()
    await page.goto('/#/chaos-lab')
    await expect(cardOf(page, FAULT)).toContainText('Log in with GitHub to break it yourself')
    await expect(breakIt(page, FAULT)).toBeDisabled()
    expect((await page.request.post('/api/chaos/runs', { data: { scenario: FAULT.id } })).status()).toBe(401)
    await picture(page, 'locked')
    await page.close()
  })

  const viewer = await (await browser.newContext()).newPage() // everybody has a browser of their own
  await logIn(viewer.context(), 'viewer')
  await test.step(`a visitor with an ordinary login breaks it: ${FAULT.name}`, async () => {
    await viewer.goto('/#/chaos-lab')
    await expect(breakIt(viewer, FAULT)).toBeEnabled()
    await breakIt(viewer, FAULT).click()
    note('pressed_at')
    await expect(viewer.getByRole('heading', { name: `Live now: ${FAULT.name}` })).toBeVisible()
    await picture(viewer, 'started')
  })

  await test.step('nobody else can start a second fault meanwhile', async () => {
    const page = await (await browser.newContext()).newPage()
    const token = await logIn(page.context(), 'engineer')
    await page.goto('/#/chaos-lab')
    await expect(breakIt(page, KILL)).toBeDisabled()
    await expect(cardOf(page, KILL)).toContainText('One fault at a time')
    const forced = await page.request.post('/api/chaos/runs', { data: { scenario: KILL.id }, headers: { Authorization: `Bearer ${token}` } })
    expect(forced.status()).toBe(409)
    await page.close()
  })

  await test.step('OpsPilot notices by itself: the visitor is taken to the live incident', async () => {
    await expect(viewer.getByRole('status')).toContainText('has not been told', { timeout: 5 * MINUTE })
    await picture(viewer, 'broken')
    await expect(viewer).toHaveURL(/#\/incidents\/.+/, { timeout: 10 * MINUTE })
    note('noticed_at')
    note('incident', viewer.url().split('/').pop())
    await expect(viewer.getByText(/^Live ·/)).toBeVisible() // not the recording
    const map = viewer.getByRole('img', { name: /^Blast radius of/ })
    await expect(map.getByText('alarmed first')).toBeVisible({ timeout: 5 * MINUTE }) // drawn, not only its frame
    await picture(viewer, 'investigating')
  })

  const { fault_in_at: since } = ((await (await viewer.request.get('/api/chaos')).json()) as { run: { fault_in_at: string } }).run
  note('fault_in_at', since)

  const admin = await (await browser.newContext()).newPage()
  const rejected: string[] = []
  let healed = ''
  await test.step('an admin rejects a wrong plan and approves the right one, on the page', async () => {
    while (healed === '') {
      const { incident_id: id, plan } = await nextPlan(admin, since, rejected)
      const what = `${plan.action} on ${plan.target}`
      const right = FAULT.remediation.includes(plan.action) && plan.target === FAULT.truthService

      await logIn(admin.context(), 'admin')
      await admin.goto(`/#/incidents/${id}`)
      await admin.reload() // the page asks who is logged in only when it opens
      const box = admin.getByRole('region', { name: 'Remediation' })
      await expect(box).toContainText(what)
      await expect(box.getByRole('status')).toHaveCount(0) // no "Rejected" left over from the plan before
      if (right) {
        // The visitor who broke it may watch, but not answer
        await logIn(viewer.context(), 'viewer')
        await viewer.goto(`/#/incidents/${id}`)
        await viewer.reload()
        const theirs = viewer.getByRole('region', { name: 'Remediation' })
        await expect(theirs).toContainText('only an admin can approve or reject')
        await expect(theirs.getByRole('button', { name: 'Approve' })).toBeDisabled()
        await picture(viewer, 'plan-as-a-visitor')
        await picture(admin, 'plan-as-the-admin')
      }
      await box.getByRole('button', { name: right ? 'Approve' : 'Reject' }).click()
      await expect(box.getByRole('status')).toContainText(right ? 'Approved' : 'Rejected')
      if (right) {
        healed = id
        note('approved_at')
        note('approved', what)
      } else {
        rejected.push(what)
        await picture(admin, 'rejected')
      }
      note('rejected', rejected)
    }
  })

  await test.step('the executor carries it out and the shop recovers', async () => {
    const timeline = viewer.getByRole('region', { name: 'Timeline' })
    await expect(timeline).toContainText('rolled', { timeout: 3 * MINUTE })
    await expect(timeline).toContainText('recovered: ', { timeout: 20 * MINUTE })
    note('recovered_at')
    note('healed', healed)
    await expect(viewer.getByRole('region', { name: 'Postmortem' })).toBeVisible()
    await picture(viewer, 'recovered')
  })

  await test.step('the lab says who repaired it', async () => {
    await viewer.goto('/#/chaos-lab')
    await expect(viewer.getByRole('heading', { name: `Last live run: ${FAULT.name}` })).toBeVisible({ timeout: 10 * MINUTE })
    await expect(viewer.getByRole('status')).toContainText('the approved fix repaired the shop')
    await picture(viewer, 'over')
  })

  await test.step('one start per person every 10 minutes', async () => {
    const card = cardOf(viewer, KILL)
    await logIn(viewer.context(), 'viewer')
    await viewer.reload()
    // Refused until 10 minutes after the first start, then taken: pressed again and again, as a person would
    await expect(async () => {
      await breakIt(viewer, KILL).click({ timeout: 1000 })
      await expect(viewer.getByRole('heading', { name: `Live now: ${KILL.name}` })).toBeVisible({ timeout: 3000 })
    }).toPass({ timeout: 12 * MINUTE, intervals: [1000, 10_000] })
    // A killed pod is replaced by Kubernetes: this run is over in a few minutes, well before the 10 are. If OpsPilot
    // notices it, the page takes the visitor to that incident: back to the lab, as they would go
    await expect(async () => {
      await viewer.goto('/#/chaos-lab')
      await expect(viewer.getByRole('heading', { name: `Last live run: ${KILL.name}` })).toBeVisible({ timeout: 3000 })
    }).toPass({ timeout: 9 * MINUTE, intervals: [1000, 5000] })
    await breakIt(viewer, KILL).click()
    await expect(card.getByRole('alert')).toContainText('Try again in')
    await picture(viewer, 'too-soon')
    note('finished_at')
  })
})
