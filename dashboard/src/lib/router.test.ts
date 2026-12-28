import { describe, expect, it } from 'vitest'
import { PAGES, incidentIdFromHash, pageFromHash } from './router'

describe('pageFromHash', () => {
  it.each(PAGES.map((p) => [`#/${p.id}`, p.id] as const))('%s opens %s', (hash, id) => {
    expect(pageFromHash(hash)).toBe(id)
  })

  it('falls back to the overview for an empty or unknown hash', () => {
    expect(pageFromHash('')).toBe('overview')
    expect(pageFromHash('#')).toBe('overview')
    expect(pageFromHash('#/nope')).toBe('overview')
  })

  it('has no replay page where the shop does not stand beside it', () => {
    expect(PAGES.map((page) => page.id)).not.toContain('replay')
    expect(pageFromHash('#/replay')).toBe('overview')
  })

  it('looks only at the first segment, so #/incidents/<id> (12.6) stays on the Incidents page', () => {
    expect(pageFromHash('#/incidents/abc-123')).toBe('incidents')
  })

  it('accepts a hash without the slash', () => {
    expect(pageFromHash('#evals')).toBe('evals')
  })
})

describe('incidentIdFromHash', () => {
  it('reads the id of #/incidents/<id>', () => {
    expect(incidentIdFromHash('#/incidents/abc-123')).toBe('abc-123')
    expect(incidentIdFromHash('#incidents/abc-123')).toBe('abc-123')
  })

  it('decodes an escaped id', () => {
    expect(incidentIdFromHash('#/incidents/a%2Fb')).toBe('a/b')
  })

  it('is null on the list, on other pages and on an empty id', () => {
    expect(incidentIdFromHash('#/incidents')).toBeNull()
    expect(incidentIdFromHash('#/incidents/')).toBeNull()
    expect(incidentIdFromHash('#/evals/abc')).toBeNull()
    expect(incidentIdFromHash('')).toBeNull()
  })

  it('does not crash on a broken % escape', () => {
    expect(incidentIdFromHash('#/incidents/%E0%A4%A')).toBeNull()
  })
})
