import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

// What the public Pages site promises (ADR 0016): everything it shows is a recording, and says which CI run made it.
// The same rules run on the published page by .github/scripts/pages_smoke.py; here they fail before a PR is opened.
const NAMES = ['health', 'incidents', 'scenarios', 'evals'] as const
const RUN_URL = /^https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/actions\/runs\/\d+$/

const read = (name: string) => JSON.parse(readFileSync(join(__dirname, '../../public/recorded', `${name}.json`), 'utf8')) as Record<string, unknown>

describe.each(NAMES)('the %s recording', (name) => {
  const file = read(name)
  const provenance = file.provenance as Record<string, unknown>

  it('says it is a recording', () => {
    expect(provenance.kind).toBe('recording')
  })

  it('links to the GitHub Actions run it came from, and names the commit', () => {
    expect(provenance.runUrl).toMatch(RUN_URL)
    expect(typeof provenance.commit === 'string' && provenance.commit !== '').toBe(true)
    expect(typeof provenance.note === 'string' && provenance.note !== '').toBe(true)
  })
})

describe('the recorded incidents', () => {
  const incidents = read('incidents').incidents as Array<Record<string, unknown>>

  it('are not an empty list', () => {
    expect(incidents.length).toBeGreaterThan(0)
  })

  it('each carry the label that says what was injected and what the grader said', () => {
    for (const incident of incidents) expect(typeof incident.recorded === 'object' && incident.recorded !== null, String(incident.id)).toBe(true)
  })

  it('each link to the CI run they were recorded in (the page-level link covers only the graded run)', () => {
    for (const incident of incidents) {
      const run = (incident.recorded as Record<string, unknown>).run as Record<string, unknown> | undefined
      expect(run?.url, String(incident.id)).toMatch(RUN_URL)
      expect(['graded', 'remediation']).toContain(run?.kind)
    }
  })
})

describe('the recorded scenarios', () => {
  it('have a real boolean `public`: the Chaos Lab filters on it, so "true" the string would offer a scenario it must not', () => {
    const cards = read('scenarios').scenarios as Array<Record<string, unknown>>
    expect(cards.length).toBeGreaterThan(0)
    for (const card of cards) expect(typeof card.public, String(card.id)).toBe('boolean')
  })
})

describe('what is published', () => {
  // The audit before the first publish (5.4): the files are public the moment Pages serves them
  const text = NAMES.map((n) => readFileSync(join(__dirname, '../../public/recorded', `${n}.json`), 'utf8')).join('\n')

  it.each([
    ['an email address', /[\w.+-]+@[\w-]+\.[a-z]{2,}/i],
    ['a GitHub or cloud token', /ghp_\w{10,}|github_pat_|gho_\w{10,}|AKIA[0-9A-Z]{12,}|AIza[\w-]{20,}|sk-[\w]{20,}|-----BEGIN/],
    ['a JWT or bearer token', /eyJ[\w-]{15,}\.|[Bb]earer [\w.-]{12,}/],
    ['a path on a developer machine', /\/Users\/\w+|\/home\/\w+/],
    // 10.244.x.x is kind's default pod subnet: a Prometheus `instance` label names a pod of a CI cluster that is gone (the
    // C07 evidence of the remediation run). Any other private address would be a real network leaking, so still refused.
    ['a private network address', /\b(10\.(?!244\.)\d+\.\d+\.\d+|192\.168\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+)\b/],
  ])('holds no %s', (_what, pattern) => {
    expect(text).not.toMatch(pattern)
  })
})
