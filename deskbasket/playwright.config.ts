import { defineConfig, devices } from '@playwright/test'

// Both builds, each served as plain files, the way they will be hosted. The computer's own Chrome: nothing to download
const MODES = [
  { name: 'demo', port: 4273 },
  { name: 'live', port: 4274 },
]

export default defineConfig({
  testDir: 'tests',
  outputDir: 'test-results',
  fullyParallel: true,
  workers: '75%', // of the processors: half of them (the default) would leave the tests waiting for each other
  forbidOnly: process.env.CI !== undefined,
  reporter: process.env.CI === undefined ? 'list' : [['list'], ['html', { open: 'never' }]],
  use: { ...devices['Desktop Chrome'], channel: 'chrome', viewport: { width: 1280, height: 800 }, screenshot: 'only-on-failure', trace: 'retain-on-failure' },
  projects: MODES.map(({ name, port }) => ({ name, use: { baseURL: `http://127.0.0.1:${String(port)}/` } })),
  webServer: MODES.map(({ name, port }) => ({
    // --bypass-lock: Vite wants one preview per project, and here two are meant
    command: `npx vite preview --outDir dist/${name} --host 127.0.0.1 --port ${String(port)} --strictPort --bypass-lock`,
    env: { VITE_DESKBASKET_MODE: name },
    url: `http://127.0.0.1:${String(port)}/`,
    reuseExistingServer: false,
  })),
})
