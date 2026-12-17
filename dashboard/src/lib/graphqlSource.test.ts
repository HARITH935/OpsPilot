import { describe, expect, it, vi } from 'vitest'
import { graphqlSource, LIVE_REFRESH_MS, recordedSource, withFallback } from './healthSource'
import type { HealthSnapshot } from '../types/health'

const answer = (data: unknown) => JSON.stringify({ data })
const reply = (body: string, init: ResponseInit = { status: 200 }) => () => Promise.resolve(new Response(body, init))
const NOW = new Date('2026-12-17T10:00:00Z')

const GOOD = answer({
  serviceHealth: [
    { name: 'order-service', requestsPerSecond: 10.8, errorShare: 0, p95Seconds: 0.12 },
    { name: 'payment-service', requestsPerSecond: 0, errorShare: null, p95Seconds: null }, // idle: no data, not 0 %
  ],
  serviceLinks: [{ caller: 'api-gateway', callee: 'order-service', calls: 42 }],
})

describe('graphqlSource', () => {
  it('asks /graphql for both lists in one POST, without a cookie or CSRF header', async () => {
    const fetchFn = vi.fn(reply(GOOD))
    await graphqlSource('/graphql', fetchFn, () => NOW).load()
    expect(fetchFn).toHaveBeenCalledTimes(1)
    const [url, init] = fetchFn.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toBe('/graphql')
    expect(init.method).toBe('POST')
    expect(new Headers(init.headers).get('Content-Type')).toBe('application/json')
    const query = (JSON.parse(init.body as string) as { query: string }).query
    expect(query).toContain('serviceHealth')
    expect(query).toContain('serviceLinks')
    expect(query).not.toContain('mutation')
    expect(init.credentials).toBeUndefined()
  })

  it('turns the answer into a LIVE snapshot, nulls kept (no data is not 0 %)', async () => {
    const snapshot = await graphqlSource('/graphql', reply(GOOD), () => NOW).load()
    expect(snapshot.provenance.kind).toBe('live')
    expect(snapshot.provenance.capturedAt).toBe('2026-12-17T10:00:00.000Z')
    expect(snapshot.services).toEqual([
      { name: 'order-service', requestsPerSecond: 10.8, errorShare: 0, p95Seconds: 0.12 },
      { name: 'payment-service', requestsPerSecond: 0, errorShare: null, p95Seconds: null },
    ])
    expect(snapshot.links).toEqual([{ caller: 'api-gateway', callee: 'order-service', calls: 42 }])
  })

  it('asks again every 15 s, the scrape interval', () => {
    expect(graphqlSource('/graphql').refreshMs).toBe(LIVE_REFRESH_MS)
    expect(LIVE_REFRESH_MS).toBe(15_000)
  })

  it('reports the agent\'s own reason when GraphQL answers 200 with errors', async () => {
    const body = JSON.stringify({ data: null, errors: [{ message: 'service health is not available here' }] })
    await expect(graphqlSource('/graphql', reply(body)).load()).rejects.toThrow('service health is not available here')
  })

  it('names the wait when the gateway rate-limits (429 + Retry-After)', async () => {
    const limited = reply('', { status: 429, headers: { 'Retry-After': '7' } })
    await expect(graphqlSource('/graphql', limited).load()).rejects.toThrow('rate-limited; try again in 7 s')
  })

  it.each([
    ['a gateway timeout', reply('', { status: 504 }), '/graphql answered 504'],
    ['an answer that is not an object', reply('[]'), 'not an object'],
    ['an answer without data', reply('{}'), 'no data'],
    ['a service with a string for a number', reply(answer({ serviceHealth: [{ name: 'a', requestsPerSecond: '1', errorShare: 0, p95Seconds: 0 }], serviceLinks: [] })), 'neither a number nor null'],
    ['a missing list', reply(answer({ serviceHealth: [] })), 'must be lists'],
  ])('fails on %s', async (_name, fetchFn, message) => {
    await expect(graphqlSource('/graphql', fetchFn).load()).rejects.toThrow(message)
  })
})

const recording = (): HealthSnapshot => ({
  provenance: { kind: 'recording', capturedAt: '2026-12-15T13:05:11Z', note: 'Recorded in CI.', runUrl: 'https://example.test/run' },
  services: [{ name: 'a', requestsPerSecond: 1, errorShare: 0, p95Seconds: 0.1 }],
  links: [],
})

describe('withFallback', () => {
  const recorded = { load: () => Promise.resolve(recording()) }

  it('uses the live numbers while they work, and keeps the refresh interval', async () => {
    const live = graphqlSource('/graphql', reply(GOOD), () => NOW)
    const source = withFallback(live, recorded)
    expect((await source.load()).provenance.kind).toBe('live')
    expect(source.refreshMs).toBe(LIVE_REFRESH_MS)
  })

  it('shows the recording when live fails: still labelled a recording, with its run, and says why', async () => {
    const live = graphqlSource('/graphql', reply('', { status: 503 }))
    const snapshot = await withFallback(live, recorded).load()
    expect(snapshot.provenance.kind).toBe('recording') // never passed off as live (ADR 0016)
    expect(snapshot.provenance.runUrl).toBe('https://example.test/run')
    expect(snapshot.provenance.note).toContain('Live numbers unavailable (/graphql answered 503)')
    expect(snapshot.provenance.note).toContain('Recorded in CI.')
  })

  it('fails when the recording fails too (nothing honest left to show)', async () => {
    const live = graphqlSource('/graphql', reply('', { status: 503 }))
    const missing = recordedSource('./x.json', reply('', { status: 404 }))
    await expect(withFallback(live, missing).load()).rejects.toThrow('./x.json answered 404')
  })
})
