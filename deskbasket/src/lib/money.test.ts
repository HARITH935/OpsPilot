import { expect, it } from 'vitest'
import { showCents, showPrice, toCents } from './money'

it('adds up in cents, where dollars go wrong', () => {
  expect(3 * 89.99).not.toBe(269.97)
  expect(showCents(3 * toCents(89.99))).toBe('$269.97')
})

it('always shows two decimals', () => {
  expect(showPrice(39.5)).toBe('$39.50')
  expect(showPrice(329)).toBe('$329.00')
  expect(showCents(123_456_789)).toBe('$1,234,567.89')
})
