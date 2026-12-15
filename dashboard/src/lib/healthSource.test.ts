import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it, vi } from 'vitest'
import { statusOf } from './health'
import { parseSnapshot, recordedSource } from './healthSource'

const good = () => ({
  provenance: { kind: 'recording', capturedAt: '2026-12-15T13:05:11Z', note: 'n', runUrl: 'https://example.test/run', commit: 'abc' },
  services: [{ name: 'a', requestsPerSecond: 1, errorShare: 0, p95Seconds: null }],
  links: [{ caller: 'a', callee: 'b', calls: 3 }],
})

describe('parseSnapshot', () => {
  it('accepts a snapshot, nulls included', () => {
    const parsed = parseSnapshot(good())
    expect(parsed.services[0]).toEqual({ name: 'a', requestsPerSecond: 1, errorShare: 0, p95Seconds: null })
    expect(parsed.provenance.runUrl).toBe('https://example.test/run')
  })

  it('refuses a recording that does not link to its run: ADR 0016 wants every recording traceable', () => {
    const data = good()
    delete (data.provenance as { runUrl?: string }).runUrl
    expect(() => parseSnapshot(data)).toThrow('link to the run')
  })

  it.each([
    ['not an object', 'x'],
    ['no provenance', { ...good(), provenance: undefined }],
    ['an unknown kind', { ...good(), provenance: { ...good().provenance, kind: 'guess' } }],
    ['services that are not a list', { ...good(), services: 'a' }],
    ['a nameless service', { ...good(), services: [{ name: '', requestsPerSecond: 1, errorShare: 0, p95Seconds: 0 }] }],
    ['a value that is a string', { ...good(), services: [{ name: 'a', requestsPerSecond: '1', errorShare: 0, p95Seconds: 0 }] }],
    ['a value that is NaN', { ...good(), services: [{ name: 'a', requestsPerSecond: NaN, errorShare: 0, p95Seconds: 0 }] }],
    ['a link without calls', { ...good(), links: [{ caller: 'a', callee: 'b' }] }],
  ])('rejects %s', (_name, data) => {
    expect(() => parseSnapshot(data)).toThrow('health snapshot')
  })
})

describe('recordedSource', () => {
  it('loads and checks the snapshot', async () => {
    const fetchFn = vi.fn(() => Promise.resolve(new Response(JSON.stringify(good()), { status: 200 })))
    const snapshot = await recordedSource('./recorded/health.json', fetchFn).load()
    expect(snapshot.links).toHaveLength(1)
    expect(fetchFn).toHaveBeenCalledWith('./recorded/health.json')
  })
  it('fails with the address when the file is missing', async () => {
    const fetchFn = vi.fn(() => Promise.resolve(new Response(null, { status: 404 })))
    await expect(recordedSource('./x.json', fetchFn).load()).rejects.toThrow('./x.json answered 404')
  })
})

describe('the committed recording (public/recorded/health.json)', () => {
  const snapshot = parseSnapshot(JSON.parse(readFileSync(join(import.meta.dirname, '../../public/recorded/health.json'), 'utf8')))

  it('is a recording that names its CI run and commit', () => {
    expect(snapshot.provenance.kind).toBe('recording')
    expect(snapshot.provenance.runUrl).toMatch(/^https:\/\/github\.com\/HARITH935\/OpsPilot\/actions\/runs\/\d+$/)
    expect(snapshot.provenance.commit).toMatch(/^[0-9a-f]{40}$/)
  })
  it('has the four services of the shop, the saga\'s cycle, and payment-service without data', () => {
    expect(snapshot.services.map((s) => s.name)).toEqual(['api-gateway', 'inventory-service', 'order-service', 'payment-service'])
    const has = (a: string, b: string) => snapshot.links.some((l) => l.caller === a && l.callee === b)
    expect(has('order-service', 'payment-service') && has('payment-service', 'order-service')).toBe(true)
    const status = Object.fromEntries(snapshot.services.map((s) => [s.name, statusOf(s)]))
    expect(status).toEqual({ 'api-gateway': 'healthy', 'inventory-service': 'healthy', 'order-service': 'healthy', 'payment-service': 'unknown' })
  })
})
