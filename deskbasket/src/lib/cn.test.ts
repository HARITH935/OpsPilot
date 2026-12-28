import { describe, expect, it } from 'vitest'
import { cn } from './cn'

describe('cn', () => {
  it('keeps a size beside a colour: our names, which it had to be told', () => {
    expect(cn('text-body text-abyss')).toBe('text-body text-abyss')
    expect(cn('rounded-card shadow-1')).toBe('rounded-card shadow-1')
  })

  it('lets the later class win', () => {
    expect(cn('p-4 text-body', 'p-2 text-small')).toBe('p-2 text-small')
    expect(cn('bg-lagoon', false, 'bg-white')).toBe('bg-white')
  })
})
