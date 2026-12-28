import { defineConfig } from '@playwright/test'
import { STAND_IN_PORT } from './live/stand-in'

// The browser test of "Break it yourself" (live/break-it.live.ts): one test, two backends.
//   npm run test:live                                    a stand-in (live/stand-in.ts): a minute, no cluster
//   VITE_GATEWAY_URL=http://localhost npm run test:live  the real shop, lab and agent (the chaos workflow's "live" run)
const real = process.env.VITE_GATEWAY_URL !== undefined
const page = 'http://localhost:4173'

export default defineConfig({
  testDir: 'live',
  testMatch: '*.live.ts',
  timeout: real ? 80 * 60_000 : 120_000,
  globalSetup: real ? undefined : './live/stand-in.ts',
  outputDir: 'live-results',
  reporter: 'list',
  use: { baseURL: page, channel: 'chrome' }, // the Chrome that is installed: on a laptop and on GitHub's machines
  webServer: {
    // The built page. Its server passes /api, /auth and /graphql on to the gateway (vite.config.ts): one origin
    command: 'npx vite build && npx vite preview --port 4173 --strictPort',
    url: page,
    env: { VITE_GATEWAY_URL: process.env.VITE_GATEWAY_URL ?? `http://127.0.0.1:${String(STAND_IN_PORT)}` },
  },
})
