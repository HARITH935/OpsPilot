import { spawnSync } from 'node:child_process'
import { cpSync, existsSync, rmSync } from 'node:fs'
import { join } from 'node:path'

// Both sites at one address, the way they are published (pages.yml): the front page and the shop from dist/demo, and OpsPilot
// (dashboard/) under opspilot/, with the replay that is connected to the shop. Usage: node tools/site.ts → dist/site
const demo = join(import.meta.dirname, '../dist/demo')
const site = join(import.meta.dirname, '../dist/site')
const opspilot = join(import.meta.dirname, '../../dashboard')

if (!existsSync(demo)) throw new Error('There is no dist/demo yet: npm run build:demo')
if (!existsSync(join(opspilot, 'node_modules'))) throw new Error('OpsPilot has no packages yet: npm ci in dashboard/')

rmSync(site, { recursive: true, force: true })
cpSync(demo, site, { recursive: true })
const { status } = spawnSync('npx', ['vite', 'build', '--outDir', join(site, 'opspilot'), '--emptyOutDir', '--bypass-lock', '--logLevel', 'error'], {
  cwd: opspilot,
  env: { ...process.env, VITE_REPLAY: 'true', VITE_WITH_SHOP: 'true' },
  stdio: 'inherit',
})
if (status !== 0) process.exit(status ?? 1)
console.log(`dist/site: / and /shop/ from dist/demo, /opspilot/ from dashboard/`)
