import { spawnSync } from 'node:child_process'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import { readMode } from './mode.ts'

describe('the mode setting', () => {
  it('takes the two modes', () => {
    expect(readMode('demo')).toBe('demo')
    expect(readMode('live')).toBe('live')
  })

  it.each([undefined, '', 'Demo', 'production', 'true'])('refuses %o and says what to do', (setting) => {
    expect(() => readMode(setting)).toThrow(/must be "demo" or "live".*build:demo/)
  })

  it.each([
    { setting: undefined, complaint: 'it is missing' },
    { setting: 'production', complaint: 'it is "production"' },
  ])('stops a real build when $complaint', ({ setting, complaint }) => {
    const env = Object.fromEntries(Object.entries(process.env).filter(([name]) => name !== 'VITE_DESKBASKET_MODE'))
    const root = join(import.meta.dirname, '..')
    const build = spawnSync(process.execPath, ['node_modules/vite/bin/vite.js', 'build', '--outDir', 'dist/none'], {
      cwd: root,
      env: setting === undefined ? env : { ...env, VITE_DESKBASKET_MODE: setting },
      encoding: 'utf8',
    })
    expect(build.status).not.toBe(0)
    expect(build.stderr).toContain(`VITE_DESKBASKET_MODE must be "demo" or "live", and ${complaint}`)
  })
})
