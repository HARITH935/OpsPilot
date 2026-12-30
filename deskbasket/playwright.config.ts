import { defineConfig, devices } from '@playwright/test'

// Both builds of the shop, and the site as it is published, with the real OpsPilot under opspilot/ (tools/site.ts).
// Each is served as plain files, the way it will be hosted. The computer's own Chrome: nothing to download
const TOGETHER = 'together.spec.ts'
const SITES = [
  { name: 'demo', port: 4273, tests: { testIgnore: TOGETHER } },
  { name: 'live', port: 4274, tests: { testIgnore: TOGETHER } },
  { name: 'site', port: 4275, tests: { testMatch: TOGETHER } },
]

// An address where the two apps are served already, like the public page (pages.yml): then only their common tests run, there
const SERVED = process.env.SITE_URL
const servedHere = SERVED === undefined ? SITES : []

export default defineConfig({
  testDir: 'tests',
  outputDir: 'test-results',
  fullyParallel: true,
  workers: '75%', // of the processors: half of them (the default) would leave the tests waiting for each other
  forbidOnly: process.env.CI !== undefined,
  reporter: process.env.CI === undefined ? 'list' : [['list'], ['html', { open: 'never' }]],
  use: { ...devices['Desktop Chrome'], channel: 'chrome', viewport: { width: 1280, height: 800 }, screenshot: 'only-on-failure', trace: 'retain-on-failure' },
  projects: [
    ...servedHere.map(({ name, port, tests }) => ({ name, ...tests, use: { baseURL: `http://127.0.0.1:${String(port)}/` } })),
    ...(SERVED === undefined ? [] : [{ name: 'public', testMatch: TOGETHER, use: { baseURL: SERVED } }]),
  ],
  webServer: servedHere.map(({ name, port }) => ({
    // --bypass-lock: Vite wants one preview per project, and here three are meant
    command: `npx vite preview --outDir dist/${name} --host 127.0.0.1 --port ${String(port)} --strictPort --bypass-lock`,
    env: { VITE_DESKBASKET_MODE: name === 'live' ? 'live' : 'demo' },
    url: `http://127.0.0.1:${String(port)}/`,
    reuseExistingServer: false,
  })),
})
