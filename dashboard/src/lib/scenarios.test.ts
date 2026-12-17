import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it, vi } from 'vitest'
import { parseDetail } from './incidentDetail'
import { breakItState, nextShown, offsetLabel, parseScenarioList, publicScenarios, recordedScenarios, replayOutcome } from './scenarios'
import type { Viewer } from '../types/auth'
import type { Scenario } from '../types/scenarios'

const card = (over: Record<string, unknown> = {}) => ({
  id: 'C05',
  name: 'Bad deploy',
  description: 'order-service gets a new revision',
  public: true,
  truthService: 'order-service',
  truthCategory: 'faulty_release',
  remediation: ['ROLLBACK_DEPLOYMENT'],
  incidentId: 'abc',
  outcome: 'correct',
  ...over,
})
const list = (scenarios: unknown[] = [card()]) => ({
  provenance: { kind: 'recording', capturedAt: '2026-12-16T14:34:47Z', note: 'n', runUrl: 'https://example.test/run' },
  scenarios,
})

describe('parseScenarioList', () => {
  it('reads the cards', () => {
    const parsed = parseScenarioList(list([card(), card({ id: 'C08', incidentId: null, outcome: 'no alert' })]))
    expect(parsed.scenarios.map((s) => [s.id, s.incidentId])).toEqual([['C05', 'abc'], ['C08', null]])
    expect(parsed.provenance.runUrl).toBe('https://example.test/run')
  })

  it('refuses a recording that does not link to its run: ADR 0016', () => {
    const data = list()
    delete (data.provenance as { runUrl?: string }).runUrl
    expect(() => parseScenarioList(data)).toThrow('link to the run')
  })

  it.each([
    ['not an object', 'x'],
    ['scenarios that are not a list', { ...list(), scenarios: 'x' }],
    ['a card with no id', list([card({ id: '' })])],
    ['a public flag that is a string: "false" must not read as truthy', list([card({ public: 'false' })])],
    ['a remediation that is not names', list([card({ remediation: [1] })])],
    ['an incidentId that is a number', list([card({ incidentId: 5 })])],
    ['a card with no name', list([card({ name: undefined })])],
  ])('rejects %s', (_name, data) => {
    expect(() => parseScenarioList(data)).toThrow()
  })
})

describe('publicScenarios: the whitelist of Part A section 9', () => {
  it('lists only what is marked public', () => {
    const parsed = parseScenarioList(list([card(), card({ id: 'C03', public: false })]))
    expect(publicScenarios(parsed).map((s) => s.id)).toEqual(['C05'])
  })
})

describe('breakItState: live injection is off, and always says why', () => {
  const anonymous: Viewer = { status: 'anonymous' }
  const user: Viewer = { status: 'user', me: { subject: 'github:octocat', roles: ['VIEWER'], expiresAt: '2026-12-17T10:00:00Z' } }

  it.each<[string, Viewer, boolean, string]>([
    ['the Pages build', anonymous, true, 'no cluster'],
    ['a visitor who is not logged in', anonymous, false, 'Log in with GitHub'],
    ['a logged-in user: the Chaos API does not exist yet', user, false, 'Chaos API'],
    ['while it is still asking who you are', { status: 'loading' }, false, 'Checking'],
    ['when the gateway does not answer', { status: 'error', message: 'x' }, false, 'did not answer'],
  ])('%s', (_name, viewer, replayMode, words) => {
    const state = breakItState(viewer, replayMode)
    expect(state.enabled).toBe(false)
    expect(state.reason).toContain(words)
  })

  it('on the Pages build even a logged-in user gets the no-cluster reason', () => {
    expect(breakItState(user, true).reason).toContain('no cluster')
  })
})

describe('offsetLabel', () => {
  it.each([
    ['2026-12-16T14:04:00Z', '2026-12-16T14:04:00Z', '+0:00'],
    ['2026-12-16T14:04:00Z', '2026-12-16T14:04:09Z', '+0:09'],
    ['2026-12-16T14:04:00Z', '2026-12-16T14:05:24Z', '+1:24'],
    ['2026-12-16T14:04:00Z', '2026-12-16T15:04:00Z', '+60:00'],
    ['2026-12-16T14:04:30Z', '2026-12-16T14:04:00Z', '+0:00'], // before the start never shows a minus
  ])('%s -> %s is %s', (start, at, label) => {
    expect(offsetLabel(start, at)).toBe(label)
  })
})

describe('nextShown', () => {
  it('adds a step and stops at the total', () => {
    expect(nextShown(1, 5)).toBe(2)
    expect(nextShown(5, 5)).toBe(5)
    expect(nextShown(4, 5)).toBe(5)
  })
})

describe('replayOutcome', () => {
  const scenario = parseScenarioList(list()).scenarios[0] as Scenario
  it('says right when the agent matched the truth', () => {
    expect(replayOutcome(scenario, 'order-service', 'faulty_release')).toBe('The agent named order-service / faulty_release: right.')
  })
  it('says wrong beside the truth: right service, wrong category is still wrong', () => {
    const words = replayOutcome(scenario, 'order-service', 'transient')
    expect(words).toContain('order-service / transient')
    expect(words).toContain('The real cause was order-service / faulty_release')
    expect(words).not.toContain('right.')
  })
  it('says so when the agent escalated without a root cause', () => {
    expect(replayOutcome(scenario, null, null)).toContain('escalated')
  })
})

describe('recordedScenarios', () => {
  it('reads the file', async () => {
    const fetchFn = vi.fn().mockResolvedValue(new Response(JSON.stringify(list())))
    expect((await recordedScenarios('s.json', fetchFn).load()).scenarios).toHaveLength(1)
  })
  it('says what could not be read', async () => {
    await expect(recordedScenarios('s.json', vi.fn().mockResolvedValue(new Response('', { status: 404 }))).load()).rejects.toThrow('s.json answered 404')
  })
})

describe('the committed recording (public/recorded/scenarios.json)', () => {
  const dir = join(__dirname, '../..')
  const read = (path: string) => JSON.parse(readFileSync(join(dir, path), 'utf8')) as unknown
  const parsed = parseScenarioList(read('public/recorded/scenarios.json'))
  const incidents = (read('public/recorded/incidents.json') as { incidents: unknown[] }).incidents.map(parseDetail)

  it('has all 12 scenarios of the catalogue, 8 of them public', () => {
    expect(parsed.scenarios).toHaveLength(12)
    expect(publicScenarios(parsed)).toHaveLength(8)
  })

  it('agrees with chaos/scenarios/*.yaml: the same ids, and `public` exactly as the YAML says (the whitelist can not drift)', () => {
    const yamlDir = join(dir, '../chaos/scenarios')
    const files = readdirSync(yamlDir).filter((f) => /^C\d+\.yaml$/.test(f))
    expect(files.length).toBeGreaterThan(0)
    for (const file of files) {
      const text = readFileSync(join(yamlDir, file), 'utf8')
      const wantPublic = /^public:\s*true\s*$/m.test(text)
      const found = parsed.scenarios.find((s) => s.id === file.replace('.yaml', ''))
      expect(found, file).toBeDefined()
      expect(found?.public, file).toBe(wantPublic)
    }
  })

  it('every replayable scenario points at an incident of the recording, recorded during that scenario', () => {
    for (const s of parsed.scenarios.filter((x) => x.incidentId !== null)) {
      const incident = incidents.find((i) => i.id === s.incidentId)
      expect(incident, s.id).toBeDefined()
      expect(incident?.recorded?.scenario, s.id).toBe(s.id)
      expect(incident?.timeline.length, s.id).toBeGreaterThan(0)
    }
  })

  it('the one scenario with no alert (C08) has nothing to replay, and is not hidden', () => {
    const c08 = parsed.scenarios.find((s) => s.id === 'C08')
    expect(c08?.incidentId).toBeNull()
    expect(c08?.public).toBe(true)
  })

  it('has every description and truth filled in (the regexes read the YAML)', () => {
    for (const s of parsed.scenarios) {
      expect(s.description.length, s.id).toBeGreaterThan(20)
      expect(s.truthService, s.id).not.toBe('')
      expect(s.truthCategory, s.id).not.toBe('')
      expect(s.remediation.length, s.id).toBeGreaterThan(0)
    }
  })
})
