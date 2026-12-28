import { describe, expect, it } from 'vitest'
import type { OrderEvent } from '../shared/bridge'
import { countOrders, pulseOf } from './pulse'

const NOW = Date.parse('2026-12-28T10:00:00.000Z')
const ago = (seconds: number) => NOW - seconds * 1000
const event = (type: OrderEvent['type'], seconds: number) => ({ id: `${String(seconds)}:${type}`, type, payload: { occurredAt: new Date(ago(seconds)).toISOString() } }) as unknown as OrderEvent
const order = (seconds: number) => [event('order-placed', seconds), event('order-confirmed', seconds - 4)]

describe('the pulse', () => {
  it('is empty when nothing happened in the last ten minutes', () => {
    expect(pulseOf([], null, NOW)).toBeNull()
    expect(pulseOf(order(700), { from: ago(900), to: ago(650) }, NOW)).toBeNull()
  })

  it('goes from the first thing that happened until now, and puts everything in its place', () => {
    const pulse = pulseOf([...order(400), event('order-failed', 100)], null, NOW)
    expect(pulse).toMatchObject({ from: ago(400), to: NOW, fault: null })
    expect(pulse?.ticks.map(({ at, failed }) => [at, failed])).toEqual([[0, false], [0.01, false], [0.75, true]])
  })

  it('shows a cancelled order as a bad one', () => {
    expect(pulseOf([event('order-cancelled', 90)], null, NOW)?.ticks).toMatchObject([{ failed: true }])
  })

  it('covers a minute at least and ten at most, and no more than the last thirty events', () => {
    expect(pulseOf(order(5), null, NOW)?.from).toBe(ago(60))
    expect(pulseOf([...order(3000), ...order(590)], null, NOW)).toMatchObject({ from: ago(590), ticks: { length: 2 } })
    const many = Array.from({ length: 40 }, (_, place) => event('order-placed', 400 - place * 10))
    expect(pulseOf(many, null, NOW)).toMatchObject({ from: ago(300), ticks: { length: 30 } })
  })

  it('ends with the newest event, also when that is newer than the last look at the clock', () => {
    const pulse = pulseOf(order(-3), null, NOW)
    expect(pulse?.to).toBe(ago(-7))
    expect(pulse?.ticks.at(-1)?.at).toBe(1)
  })

  it('marks the time of the fault, as long as it lasted', () => {
    const events = order(500)
    expect(pulseOf(events, { from: ago(400), to: ago(100) }, NOW)?.fault).toEqual({ from: 0.2, to: 0.8, started: true, fixed: true })
    expect(pulseOf(events, { from: ago(400), to: null }, NOW)?.fault).toEqual({ from: 0.2, to: 1, started: true, fixed: false })
  })

  it('makes room for the beginning of the fault, but not for more than ten minutes', () => {
    expect(pulseOf(order(30), { from: ago(120), to: null }, NOW)).toMatchObject({ from: ago(120), fault: { from: 0, started: true } })
    expect(pulseOf(order(30), { from: ago(3000), to: null }, NOW)).toMatchObject({ from: ago(600), fault: { from: 0, to: 1, started: false } })
    expect(pulseOf([], { from: ago(120), to: ago(90) }, NOW)).toMatchObject({ ticks: [], fault: { from: 0, to: 0.25 } })
  })

  it('leaves out a fault that was over before', () => {
    const many = Array.from({ length: 40 }, (_, place) => event('order-placed', 400 - place * 10))
    expect(pulseOf(many, { from: ago(380), to: ago(350) }, NOW)?.fault).toBeNull() // the picture begins 300 s ago
  })
})

describe('the numbers', () => {
  it('count what happened, and how many of the last ten tries failed', () => {
    const events = [event('order-failed', 900), ...order(800), ...Array.from({ length: 8 }, (_, place) => order(700 - place * 10)).flat(), event('order-failed', 50), event('order-cancelled', 40)]
    expect(countOrders(events)).toEqual({ placed: 9, confirmed: 9, failed: 2, failedOfLastTen: 1 })
    expect(countOrders([])).toEqual({ placed: 0, confirmed: 0, failed: 0, failedOfLastTen: 0 })
  })
})
