import { describe, expect, it } from 'vitest'
import type { CancelReason, Order } from '../shared/types'
import { isUnclear, inShort, stepsOf } from './steps'

const live: Order = { id: 'a', status: 'PENDING', totalAmount: null, cancelReason: null, items: [], createdAt: '2026-12-28T10:00:00.000Z', updatedAt: '2026-12-28T10:00:04.000Z' }
const states = (order: Order) => stepsOf(order).map(({ state }) => state)
const cancelled = (cancelReason: CancelReason, more: Partial<Order> = {}): Order => ({ ...live, status: 'CANCELLED', cancelReason, ...more })

describe('the live shop shows what the answer proves', () => {
  it('pending: stock and payment are one row, and never done', () => {
    expect(stepsOf(live).map(({ label, state }) => [label, state])).toEqual([
      ['Order received', 'done'],
      ['Checking stock and taking payment…', 'working'],
      ['Order confirmed', 'waiting'],
    ])
    expect(inShort(live)).toBe('Working on it…')
  })

  it('confirmed: all four, and no times but the ones the backend sent', () => {
    const steps = stepsOf({ ...live, status: 'CONFIRMED' })
    expect(steps.map(({ state }) => state)).toEqual(['done', 'done', 'done', 'done'])
    expect(steps.map(({ at }) => at)).toEqual([live.createdAt, undefined, undefined, undefined])
  })

  it.each([
    ['OUT_OF_STOCK', ['done', 'stopped', 'skipped', 'skipped']],
    ['UNKNOWN_PRODUCT', ['done', 'stopped', 'skipped', 'skipped']],
    ['PAYMENT_FAILED', ['done', 'done', 'stopped', 'skipped']],
    ['TIMEOUT', ['done', 'unknown', 'unknown', 'skipped']],
  ] as const)('cancelled, %s', (reason, expected) => {
    expect(states(cancelled(reason))).toEqual(expected)
    expect(isUnclear(stepsOf(cancelled(reason)))).toBe(reason === 'TIMEOUT')
  })
})

describe('the demo knows each step', () => {
  it('while it goes on, with the time of those behind it', () => {
    const order: Order = { ...live, progress: 2, stepTimes: { 1: live.createdAt, 2: '2026-12-28T10:00:01.500Z' } }
    expect(states(order)).toEqual(['done', 'done', 'working', 'waiting'])
    expect(stepsOf(order)[1]?.at).toBe('2026-12-28T10:00:01.500Z')
    expect(inShort(order)).toBe('Items reserved…')
    expect(states({ ...order, status: 'CONFIRMED', progress: 4 })).toEqual(['done', 'done', 'done', 'done'])
  })

  it('and where it stopped, also after a timeout', () => {
    expect(states(cancelled('OUT_OF_STOCK', { progress: 1 }))).toEqual(['done', 'stopped', 'skipped', 'skipped'])
    expect(states(cancelled('TIMEOUT', { progress: 2 }))).toEqual(['done', 'done', 'stopped', 'skipped'])
  })
})
