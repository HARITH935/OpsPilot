import { describe, expect, it } from 'vitest'
import { PAGES, pageFromHash } from './router'

describe('pageFromHash', () => {
  it.each(PAGES.map((p) => [`#/${p.id}`, p.id] as const))('%s opens %s', (hash, id) => {
    expect(pageFromHash(hash)).toBe(id)
  })

  it('falls back to the overview for an empty or unknown hash', () => {
    expect(pageFromHash('')).toBe('overview')
    expect(pageFromHash('#')).toBe('overview')
    expect(pageFromHash('#/nope')).toBe('overview')
  })

  it('looks only at the first segment, so #/incidents/<id> (12.6) stays on the Incidents page', () => {
    expect(pageFromHash('#/incidents/abc-123')).toBe('incidents')
  })

  it('accepts a hash without the slash', () => {
    expect(pageFromHash('#evals')).toBe('evals')
  })
})
