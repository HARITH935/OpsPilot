import { spawnSync } from 'node:child_process'
import { cpSync, existsSync, rmSync } from 'node:fs'
import { join } from 'node:path'
import { readMode } from './mode.ts'

// Both sites at one address: the first page and the shop from dist/<mode>, and OpsPilot (dashboard/) under opspilot/, with the
// replay that is connected to the shop. Usage:
//   node tools/site.ts demo → dist/site, the way it is published (pages.yml)
//   node tools/site.ts live → deploy/docker/web/site, where the shop's gateway hands it out (`make web`)
const mode = readMode(process.argv[2])
const shop = join(import.meta.dirname, '../dist', mode)
const site = mode === 'demo' ? join(import.meta.dirname, '../dist/site') : join(import.meta.dirname, '../../deploy/docker/web/site')
const opspilot = join(import.meta.dirname, '../../dashboard')

if (!existsSync(shop)) throw new Error(`There is no dist/${mode} yet: npm run build:${mode}`)
if (!existsSync(join(opspilot, 'node_modules'))) throw new Error('OpsPilot has no packages yet: npm ci in dashboard/')

rmSync(site, { recursive: true, force: true })
cpSync(shop, site, { recursive: true })
const { status } = spawnSync('npx', ['vite', 'build', '--outDir', join(site, 'opspilot'), '--emptyOutDir', '--bypass-lock', '--logLevel', 'error'], {
  cwd: opspilot,
  env: { ...process.env, VITE_REPLAY: 'true', VITE_WITH_SHOP: 'true', VITE_REAL_SHOP: String(mode === 'live') },
  stdio: 'inherit',
})
if (status !== 0) process.exit(status ?? 1)
console.log(`${site}: / and /shop/ from dist/${mode}, /opspilot/ from dashboard/`)
