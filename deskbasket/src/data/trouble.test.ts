import { describe, expect, it } from 'vitest'
import type { OrderEvent } from '../shared/bridge'
import { troubleUntil } from './trouble'

// '+' was placed, '-' failed, '.' was confirmed; one a second, from second 1 on
const START = Date.parse('2026-12-28T10:00:00.000Z')
const second = (count: number) => START + count * 1000
const TYPES = { '+': 'order-placed', '-': 'order-failed', '.': 'order-confirmed' } as const
const events = (history: string): OrderEvent[] =>
  Array.from(history, (sign, index) => ({ type: TYPES[sign as '+'], payload: { occurredAt: new Date(second(index + 1)).toISOString() } }) as unknown as OrderEvent)
const TEN_MINUTES = 600

describe('ordering is having trouble', () => {
  it.each([
    ['-', 1],
    ['+++-', 4],
    ['-++', 1], // it takes three good ones in a row
    ['-+-.+', 3],
    ['-.+.+.', 1], // a confirmed order is not another attempt
  ])('after %s, for ten minutes from the last failure', (history, failedAt) => {
    expect(troubleUntil(events(history), 0)).toBe(second(failedAt + TEN_MINUTES))
  })

  it.each([[''], ['+'], ['-+++'], ['--+++'], ['-+.+.+.']])('not after "%s"', (history) => {
    expect(troubleUntil(events(history), 0)).toBeNull()
  })

  it('no longer once the shop is repaired, until the next failure', () => {
    expect(troubleUntil(events('--'), second(2))).toBeNull()
    expect(troubleUntil(events('---'), second(2))).toBe(second(3 + TEN_MINUTES))
  })
})
