import { describe, expect, it } from 'vitest'
import type { CallLink } from '../types/health'
import { blastMap, blastWords } from './blastRadius'

const links: CallLink[] = [
  { caller: 'api-gateway', callee: 'order-service', calls: 10 },
  { caller: 'api-gateway', callee: 'inventory-service', calls: 20 },
  { caller: 'order-service', callee: 'payment-service', calls: 5 },
  { caller: 'payment-service', callee: 'order-service', calls: 5 },
]
const known = ['api-gateway', 'inventory-service', 'order-service', 'payment-service']
const roles = (service: string, radius: string[]) => Object.fromEntries(blastMap(service, radius, known, links).boxes.map((b) => [b.name, b.role]))

describe('blastMap', () => {
  it('marks who alarmed first, who can be hit too, and who is out of reach', () => {
    expect(roles('payment-service', ['payment-service', 'order-service', 'api-gateway'])).toEqual({
      'api-gateway': 'affected',
      'order-service': 'affected',
      'payment-service': 'alarmed',
      'inventory-service': 'spared',
    })
  })
  it('lights only the arrows between services of the blast radius', () => {
    const { arrows } = blastMap('payment-service', ['payment-service', 'order-service'], known, links)
    expect(arrows.filter((a) => a.inside).map((a) => [a.from, a.to, a.both])).toEqual([['order-service', 'payment-service', true]])
    expect(arrows).toHaveLength(3)
  })
  it('still draws a service the map does not know, and the one that alarmed when the radius leaves it out', () => {
    expect(roles('redis', ['order-service'])).toMatchObject({ redis: 'alarmed', 'order-service': 'affected' })
  })
  it('draws no service twice', () => {
    const names = blastMap('order-service', ['order-service', 'api-gateway'], known, links).boxes.map((b) => b.name)
    expect(new Set(names).size).toBe(names.length)
  })
})

describe('blastWords: the picture for a screen reader', () => {
  it.each([
    [[], 'no other service can be hit'],
    [['order-service'], 'no other service can be hit'], // the walk starts at the service itself
    [['order-service', 'api-gateway'], 'first: api-gateway can be hit too'],
    [['order-service', 'api-gateway', 'payment-service'], 'first: api-gateway, payment-service can be hit too'],
  ])('%j', (radius, words) => {
    expect(blastWords('order-service', radius)).toContain(words)
  })
})
