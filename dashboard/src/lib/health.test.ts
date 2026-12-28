import { describe, expect, it } from 'vitest'
import type { CallLink, HealthSnapshot, ServiceHealth } from '../types/health'
import { arrowSides, layout, mergeLinks, sloCards, statusOf } from './health'

const service = (name: string, over: Partial<ServiceHealth> = {}): ServiceHealth => ({
  name,
  requestsPerSecond: 10,
  errorShare: 0,
  p95Seconds: 0.05,
  ...over,
})

const snapshot = (services: ServiceHealth[], links: CallLink[] = []): HealthSnapshot => ({
  provenance: { kind: 'recording', capturedAt: '2026-12-15T13:05:11Z', note: 'test', runUrl: 'https://example.test/run' },
  services,
  links,
})

describe('statusOf: the SLOs of Part B section B3', () => {
  it('is healthy within both limits', () => {
    expect(statusOf(service('a'))).toBe('healthy')
  })
  it('is failing beyond 1 % errors or beyond 300 ms p95, either one', () => {
    expect(statusOf(service('a', { errorShare: 0.02 }))).toBe('failing')
    expect(statusOf(service('a', { p95Seconds: 0.4 }))).toBe('failing')
  })
  it('exactly at a limit is not beyond it: the same rule as the agent\'s evidence (value > limit)', () => {
    expect(statusOf(service('a', { errorShare: 0.01, p95Seconds: 0.3 }))).toBe('healthy')
  })
  it('is unknown, not healthy, with no data at all (a service nobody called is not "0 % errors")', () => {
    expect(statusOf(service('a', { requestsPerSecond: 0, errorShare: null, p95Seconds: null }))).toBe('unknown')
  })
  it('is judged on what it has: errors known and fine, latency unknown', () => {
    expect(statusOf(service('a', { p95Seconds: null }))).toBe('healthy')
    expect(statusOf(service('a', { p95Seconds: null, errorShare: 0.5 }))).toBe('failing')
  })
})

describe('sloCards', () => {
  const card = (s: HealthSnapshot, id: string) => {
    const found = sloCards(s).find((c) => c.id === id)
    if (!found) throw new Error(`no card ${id}`)
    return found
  }

  it('shows the worst service, not an average, and names it', () => {
    const s = snapshot([service('a', { p95Seconds: 0.05 }), service('b', { p95Seconds: 0.42 }), service('c', { p95Seconds: 0.1 })])
    expect(card(s, 'p95')).toMatchObject({ value: '420 ms', status: 'failing', detail: 'b' })
  })
  it('colours the errors card by the SLO', () => {
    const ok = snapshot([service('a', { errorShare: 0.004 })])
    expect(card(ok, 'errors')).toMatchObject({ value: '0.4 %', status: 'healthy', detail: 'a' })
    const bad = snapshot([service('a', { errorShare: 0.3 }), service('b')])
    expect(card(bad, 'errors')).toMatchObject({ value: '30.0 %', status: 'failing', detail: 'a' })
  })
  it('does not name a service when every error share is 0', () => {
    const s = snapshot([service('a'), service('b')])
    expect(card(s, 'errors')).toMatchObject({ value: '0.0 %', status: 'healthy', detail: 'none at all' })
  })
  it('says "no data" when no service has a number, and never invents a zero', () => {
    const s = snapshot([service('a', { errorShare: null, p95Seconds: null, requestsPerSecond: null })])
    expect(card(s, 'p95')).toMatchObject({ value: 'no data', status: 'unknown' })
    expect(card(s, 'errors')).toMatchObject({ value: 'no data', status: 'unknown' })
    expect(card(s, 'healthy')).toMatchObject({ value: '0 of 1', status: 'unknown' })
  })
  it('counts the services within their SLO, and flags any failing one', () => {
    const s = snapshot([service('a'), service('b', { errorShare: 0.5 }), service('c', { errorShare: null, p95Seconds: null })])
    expect(card(s, 'healthy')).toMatchObject({ value: '1 of 3', status: 'failing', detail: '1 failing' })
  })
  it('adds up the requests per second, treating "no data" as none', () => {
    const s = snapshot([service('a', { requestsPerSecond: 12.5 }), service('b', { requestsPerSecond: null }), service('c', { requestsPerSecond: 7 })])
    expect(card(s, 'traffic').value).toBe('19.5')
  })
})

describe('layout', () => {
  const link = (caller: string, callee: string): CallLink => ({ caller, callee, calls: 1 })
  const at = (placed: ReturnType<typeof layout>, name: string) => placed.find((p) => p.name === name)

  it('puts the entry in the first column and each service one column after its caller', () => {
    const placed = layout(['db', 'gw', 'order'], [link('gw', 'order'), link('order', 'db')], 'gw')
    expect([at(placed, 'gw')?.x, at(placed, 'order')?.x, at(placed, 'db')?.x]).toEqual([0, 280, 560])
  })
  it('copes with the shop\'s real cycle (the saga\'s events go both ways): every service gets one place', () => {
    const links = [link('gw', 'order'), link('order', 'pay'), link('pay', 'order'), link('order', 'inv'), link('inv', 'order'), link('pay', 'inv'), link('inv', 'pay')]
    const placed = layout(['gw', 'inv', 'order', 'pay'], links, 'gw')
    expect(placed.map((p) => p.name).sort()).toEqual(['gw', 'inv', 'order', 'pay'])
    expect(at(placed, 'gw')?.x).toBe(0)
    expect(at(placed, 'order')?.x).toBe(280)
    expect([at(placed, 'inv')?.x, at(placed, 'pay')?.x]).toEqual([560, 560]) // two in one column...
    expect(at(placed, 'inv')?.y).not.toBe(at(placed, 'pay')?.y) // ...never on top of each other
  })
  it('centres a column around y = 0', () => {
    const placed = layout(['gw', 'a', 'b'], [link('gw', 'a'), link('gw', 'b')], 'gw')
    expect((at(placed, 'a')?.y ?? 0) + (at(placed, 'b')?.y ?? 0)).toBe(0)
  })
  it('gives a service that no call reaches a column of its own at the end (redis emits no traces)', () => {
    const placed = layout(['gw', 'order', 'redis'], [link('gw', 'order')], 'gw')
    expect(at(placed, 'redis')?.x).toBe(560)
  })
  it('without the named entry it starts at the first service nobody calls, and an empty list is fine', () => {
    const placed = layout(['b', 'a'], [link('a', 'b')])
    expect([at(placed, 'a')?.x, at(placed, 'b')?.x]).toEqual([0, 280])
    expect(layout([], [])).toEqual([])
  })
})

describe('mergeLinks: one edge per pair of services', () => {
  // the shop's real Jaeger links (the recording): the saga's services call each other both ways
  const link = (caller: string, callee: string, calls: number): CallLink => ({ caller, callee, calls })
  const shop = [
    link('order-service', 'payment-service', 2108),
    link('payment-service', 'inventory-service', 961),
    link('payment-service', 'order-service', 961),
    link('api-gateway', 'order-service', 2926),
    link('api-gateway', 'payment-service', 1),
    link('inventory-service', 'payment-service', 1054),
    link('inventory-service', 'order-service', 1054),
    link('order-service', 'inventory-service', 2108),
    link('api-gateway', 'inventory-service', 7648),
  ]
  const names = ['api-gateway', 'inventory-service', 'order-service', 'payment-service']

  it('turns the 9 links into 6 edges, a double arrow where both services call each other', () => {
    const merged = mergeLinks(shop, layout(names, shop, 'api-gateway'))
    expect(merged).toHaveLength(6)
    const pair = (a: string, b: string) => merged.find((m) => [m.from, m.to].sort().join() === [a, b].sort().join())
    expect(pair('order-service', 'payment-service')).toMatchObject({ calls: 3069, both: true })
    expect(pair('inventory-service', 'order-service')).toMatchObject({ calls: 3162, both: true })
    expect(pair('api-gateway', 'inventory-service')).toMatchObject({ calls: 7648, both: false })
    expect(pair('api-gateway', 'payment-service')).toMatchObject({ calls: 1, both: false })
  })
  it('loses no call: the totals are the same before and after', () => {
    const merged = mergeLinks(shop, layout(names, shop, 'api-gateway'))
    expect(merged.reduce((sum, m) => sum + m.calls, 0)).toBe(shop.reduce((sum, l) => sum + l.calls, 0))
  })
  it('points the gateway\'s edges away from the gateway (left to right)', () => {
    const merged = mergeLinks(shop, layout(names, shop, 'api-gateway'))
    expect(merged.filter((m) => m.to === 'api-gateway')).toEqual([])
  })
  it('leaves out calls to a service the map does not show, and a service calling itself', () => {
    const links = [link('a', 'b', 1), link('a', 'redis', 5), link('b', 'b', 9)]
    expect(mergeLinks(links, layout(['a', 'b'], links, 'a'))).toEqual([{ from: 'a', to: 'b', calls: 1, both: false }])
  })
})

describe('arrowSides: an arrow never runs behind a box', () => {
  const at = (x: number, y: number) => ({ name: 'n', x, y })
  it.each([
    ['another column: right to left', at(0, 0), at(280, 120), { source: 'r', target: 'l', round: false }],
    ['the next box of the column: top to bottom', at(280, -120), at(280, 0), { source: 'b', target: 't', round: false }],
    ['a box further down the column: round the side', at(280, -120), at(280, 120), { source: 'r', target: 'r', round: true }],
  ])('%s', (_name, from, to, sides) => {
    expect(arrowSides(from, to)).toEqual(sides)
  })
})
