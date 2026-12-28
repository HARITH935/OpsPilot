import { defineConfig } from '@playwright/test'
import { STAND_IN_PORT } from './live/stand-in'

// The browser tests (live/): the same tests, in two places.
//   npm run test:live                                    the built page with a stand-in behind it (live/stand-in.ts): a
//                                                        minute, no cluster
//   LIVE_PAGE=http://localhost npm run test:live -- pages     the cluster's own page (deploy/k3s/dashboard-check.sh)
//   LIVE_PAGE=http://localhost npm run test:live -- break-it  and the whole story on it (deploy/k3s/live-check.sh)
const cluster = process.env.LIVE_PAGE
const page = cluster ?? 'http://localhost:4173'

export default defineConfig({
  testDir: 'live',
  testMatch: '*.live.ts',
  timeout: cluster === undefined ? 120_000 : 80 * 60_000,
  globalSetup: cluster === undefined ? './live/stand-in.ts' : undefined,
  outputDir: 'live-results',
  reporter: 'list',
  use: { baseURL: page, channel: 'chrome' }, // the Chrome that is installed: on a laptop and on GitHub's machines
  webServer: cluster === undefined
    ? {
        // The built page. Its server passes /api, /auth and /graphql on to the stand-in (vite.config.ts): one origin
        command: 'npx vite build && npx vite preview --port 4173 --strictPort',
        url: page,
        env: { VITE_GATEWAY_URL: `http://127.0.0.1:${String(STAND_IN_PORT)}` },
      }
    : undefined,
})
