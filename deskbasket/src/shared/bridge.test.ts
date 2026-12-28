import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import { asEvents, asFault, asMessage, asSeen, isActive, type OrderEvent } from './bridge'

const at = '2026-12-28T10:00:00.000Z'
const placed: OrderEvent = { v: 1, id: 'a1:order-placed', type: 'order-placed', payload: { mode: 'demo', occurredAt: at, orderId: 'a1', items: [{ sku: 'SKU-1', qty: 1 }] } }
const started = { v: 1, id: 'f1:fault-started', type: 'fault-started', payload: { faultId: 'f1' } }

it('the shop and OpsPilot have the same contract, word for word', () => {
  const read = (path: string) => readFileSync(join(import.meta.dirname, path), 'utf8')
  expect(read('bridge.ts')).toBe(read('../../../dashboard/src/lib/bridge.ts'))
})

describe('a message', () => {
  it('that keeps to the contract gets through', () => {
    expect(asMessage(placed)).toBe(placed)
    expect(asMessage(started)).toBe(started)
    for (const type of ['demo-reset', 'events-seen']) expect(asMessage({ v: 1, id: 'x', type, payload: {} })).not.toBeNull()
  })

  it.each([
    ['of another version', { ...placed, v: 2 }],
    ['of a kind nobody knows', { ...placed, type: 'order-shipped' }],
    ['of a kind that every object has', { ...placed, type: 'toString' }],
    ['with a field missing', { ...placed, payload: { mode: 'demo', occurredAt: at, orderId: 'a1' } }],
    ['with a time that is none', { ...placed, payload: { ...placed.payload, occurredAt: 'yesterday' } }],
    ['that is only text', '{"v":1}'],
    ['that is nothing', null],
  ])('%s is left out, without an error', (_, message) => {
    expect(asMessage(message)).toBeNull()
  })
})

it('of a list of events, what can be read is read', () => {
  expect(asEvents([placed, { ...placed, v: 2 }, null, started])).toEqual([placed])
  expect(asEvents('no list')).toEqual([])
})

describe('the fault', () => {
  const active = { state: 'active', faultId: 'f1', startedAt: at, expiresAt: '2026-12-28T10:05:00.000Z' }
  it('is active until it expires', () => {
    expect(isActive(asFault(active), Date.parse('2026-12-28T10:04:59.000Z'))).toBe(true)
    expect(isActive(asFault(active), Date.parse('2026-12-28T10:05:00.000Z'))).toBe(false)
  })
  it.each([[undefined], [{ state: 'active' }], [{ ...active, expiresAt: 'soon' }], [{ state: 'none', since: at }]])('is none when the storage says %o', (stored) => {
    expect(asFault(stored).state).toBe('none')
  })
  it('that is over says since when, and when it began', () => {
    expect(asFault({ state: 'none', since: at, startedAt: at })).toEqual({ state: 'none', since: at, startedAt: at })
    expect(asFault({ state: 'none', since: at, startedAt: 'once' })).toEqual({ state: 'none', since: at })
    expect(asFault(undefined)).toEqual({ state: 'none', since: '1970-01-01T00:00:00.000Z' })
  })
})

it('of what OpsPilot has seen, only times count', () => {
  expect(asSeen({ 'a1:order-placed': at, 'a2:order-placed': 'soon', 'a3:order-placed': 7 })).toEqual({ 'a1:order-placed': at })
  for (const other of [undefined, null, 'all of it', [at]]) expect(asSeen(other)).toEqual({})
})
