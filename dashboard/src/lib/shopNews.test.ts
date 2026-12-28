import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { asSeen } from './bridge'
import { confirmSeen } from './shopNews'

const T0 = Date.parse('2027-01-02T09:00:00Z')
const stored = new Map<string, string>()
const setItem = vi.fn((key: string, value: string) => stored.set(key, value))
const placed = (id: string) => ({ v: 1, id: `${id}:order-placed`, type: 'order-placed', payload: { mode: 'demo', occurredAt: '2027-01-02T08:59:00.000Z', orderId: id, items: [] } })
const shopSays = (...events: object[]) => { stored.set('dbk.events', JSON.stringify(events)) }
const seen = () => asSeen(JSON.parse(stored.get('dbk.seen') ?? 'null'))

beforeEach(() => {
  stored.clear()
  setItem.mockClear()
  vi.stubGlobal('localStorage', { getItem: (key: string) => stored.get(key) ?? null, setItem })
})
afterEach(() => { vi.unstubAllGlobals() })

it('writes down when each piece of the shop\'s news was read, once', () => {
  shopSays(placed('a1'))
  confirmSeen(T0)
  shopSays(placed('a1'), placed('a2'))
  confirmSeen(T0 + 5000)
  expect(seen()).toEqual({ 'a1:order-placed': '2027-01-02T09:00:00.000Z', 'a2:order-placed': '2027-01-02T09:00:05.000Z' })
  confirmSeen(T0 + 9000) // nothing new: nothing is written, or two open pages would wake each other for ever
  expect(setItem).toHaveBeenCalledTimes(2)
})

it('forgets what the shop has dropped from its list', () => {
  shopSays(placed('a1'), placed('a2'))
  confirmSeen(T0)
  shopSays(placed('a2'), placed('a3'))
  confirmSeen(T0)
  expect(Object.keys(seen())).toEqual(['a2:order-placed', 'a3:order-placed'])
})

it('writes nothing where the shop has said nothing', () => {
  confirmSeen(T0)
  expect(setItem).not.toHaveBeenCalled()
})
