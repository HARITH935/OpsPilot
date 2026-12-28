import { describe, expect, it } from 'vitest'
import type { FaultState, OrderEvent } from '../shared/bridge'
import { countSince, goFurther, STEP_COUNT, type Tour } from './tour'

const at = (second: number) => new Date(Date.parse('2026-12-28T10:00:00.000Z') + second * 1000).toISOString()
const event = (type: OrderEvent['type'], orderId: string, second: number) => ({ type, payload: { orderId, occurredAt: at(second) } }) as unknown as OrderEvent
const placed = (id: string, second: number) => event('order-placed', id, second)
const confirmed = (id: string, second: number) => event('order-confirmed', id, second)
const failed = (second: number) => event('order-failed', '-', second)

const NEVER: FaultState = { state: 'none', since: at(-99_999) }
const OUT: FaultState = { state: 'active', faultId: 'f1', startedAt: at(20), expiresAt: at(320) }
const OVER: FaultState = { state: 'none', since: at(60), startedAt: at(20) }
const START: Tour = { startedAt: at(0), done: [] }

// The whole story, piece by piece
const FIRST = [placed('a', 5), confirmed('a', 10)]
const BROKEN = [...FIRST, failed(30)]
const AGAIN = [...BROKEN, placed('b', 35), confirmed('b', 40)]
const LAST = [...AGAIN, placed('c', 70), confirmed('c', 75)]

describe('the tour', () => {
  it.each([
    ['nothing has happened', [], NEVER, []],
    ['an order is placed but not confirmed', [placed('a', 5)], NEVER, []],
    ['it is confirmed', FIRST, NEVER, [10]],
    ['the bad release is out', FIRST, OUT, [10, 20]],
    ['an order fails', BROKEN, OUT, [10, 20, 30]],
    ['trying again helps', AGAIN, OUT, [10, 20, 30, 35]],
    ['the old version is back', AGAIN, OVER, [10, 20, 30, 35, 60]],
    ['a last order goes through', LAST, OVER, [10, 20, 30, 35, 60, 75]],
  ])('goes on when %s', (_, events, fault, seconds) => {
    expect(goFurther(START, events, fault).done).toEqual(seconds.map(at))
  })

  it('takes one step after the other: what happened too early does not count', () => {
    expect(goFurther(START, [failed(3), placed('x', 4)], OUT).done).toEqual([]) // no order has gone through yet
    expect(goFurther(START, [...FIRST, failed(15)], OUT).done).toHaveLength(2) // it failed before the bad release was out
    expect(goFurther({ ...START, startedAt: at(12) }, FIRST, OUT).done).toEqual([]) // from before the tour
  })

  it('counts a bad release that was out before the tour, and none that was over', () => {
    const late = { ...START, startedAt: at(100) }
    const events = [placed('d', 105), confirmed('d', 110)]
    expect(goFurther(late, events, OUT).done).toEqual([at(110), at(110)])
    expect(goFurther(late, events, OVER).done).toEqual([at(110)])
  })

  it('ends with an order that was placed after the repair, not with one that was under way', () => {
    const underWay = [...AGAIN, placed('c', 58), confirmed('c', 63)]
    expect(goFurther(START, underWay, OVER).done).toHaveLength(5)
    expect(goFurther(START, [...underWay, placed('d', 64), confirmed('d', 69)], OVER).done.at(-1)).toBe(at(69))
  })

  it('keeps what it has reached, also when the news is gone or the replay starts again', () => {
    const finished = goFurther(START, LAST, OVER)
    expect(finished.done).toHaveLength(STEP_COUNT)
    expect(goFurther(finished, [], { ...OUT, startedAt: at(500) })).toBe(finished)
    const halfway = goFurther(START, BROKEN, OUT)
    expect(goFurther(halfway, AGAIN.slice(3), OVER).done).toEqual([10, 20, 30, 35, 60].map(at))
  })

  it('counts the orders since it began', () => {
    expect(countSince(at(20), LAST)).toEqual({ orders: 2, failed: 1 })
  })
})
