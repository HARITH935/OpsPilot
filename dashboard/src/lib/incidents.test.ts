import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it, vi } from 'vitest'
import {
  formatDuration,
  formatTime,
  graphqlIncidents,
  incidentsWithFallback,
  parseIncidentList,
  parseStatus,
  parseSummary,
  recordedIncidents,
} from './incidents'

const row = () => ({
  id: 'abc-123',
  severity: 'SEV1',
  status: 'INVESTIGATING', // GraphQL's enum name
  service: 'order-service',
  services: ['order-service', 'api-gateway'],
  startedAt: '2026-12-14T09:10:00+00:00',
  resolvedAt: null,
  mttrSeconds: null,
  rootCauseSummary: null,
})

const recording = () => ({
  provenance: { kind: 'recording', capturedAt: '2026-12-16T14:34:47Z', note: 'n', runUrl: 'https://example.test/run' },
  incidents: [row()],
})

const jsonResponse = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })

describe('parseSummary', () => {
  it('reads a GraphQL row: the enum name in upper case becomes the agent\'s lower-case status', () => {
    const parsed = parseSummary(row())
    expect(parsed.status).toBe('investigating')
    expect(parsed.severity).toBe('SEV1')
    expect(parsed.services).toEqual(['order-service', 'api-gateway'])
    expect(parsed.mttrSeconds).toBeNull()
    expect(parsed.recorded).toBeUndefined()
  })

  it('accepts a status that is already lower case (the recording) and a severity that is still null', () => {
    const parsed = parseSummary({ ...row(), status: 'escalated', severity: null })
    expect(parsed.status).toBe('escalated')
    expect(parsed.severity).toBeNull()
  })

  it('reads what a recording knows about the truth', () => {
    const parsed = parseSummary({
      ...row(),
      recorded: { cluster: 'c1', scenario: 'C05', scenarioName: 'Bad deploy', truthService: 'order-service', truthCategory: 'faulty_release', agentService: null, agentCategory: null, graded: true, outcome: 'wrong' },
    })
    expect(parsed.recorded).toMatchObject({ scenario: 'C05', graded: true, outcome: 'wrong', agentService: null })
  })

  it.each([
    ['not an object', 'x'],
    ['no id', { ...row(), id: '' }],
    ['no service', { ...row(), service: undefined }],
    ['a startedAt that is not a time', { ...row(), startedAt: 'yesterday' }],
    ['services that are not names', { ...row(), services: [1] }],
    ['an unknown status', { ...row(), status: 'EXPLODED' }],
    ['an unknown severity', { ...row(), severity: 'SEV9' }],
    ['an mttr that is a string', { ...row(), mttrSeconds: '5' }],
    ['a recorded truth without a cluster', { ...row(), recorded: { scenario: 'C01' } }],
  ])('rejects %s', (_name, data) => {
    expect(() => parseSummary(data)).toThrow('incident')
  })
})

describe('parseStatus', () => {
  it.each(['open', 'investigating', 'diagnosed', 'escalated', 'resolved'])('knows %s in both cases', (name) => {
    expect(parseStatus(name)).toBe(name)
    expect(parseStatus(name.toUpperCase())).toBe(name)
  })
})

describe('parseIncidentList', () => {
  it('keeps the order and the provenance', () => {
    const list = parseIncidentList(recording())
    expect(list.incidents.map((i) => i.id)).toEqual(['abc-123'])
    expect(list.provenance.runUrl).toBe('https://example.test/run')
    expect(list.hasMore).toBe(false)
  })

  it('refuses a recording that does not link to its run: ADR 0016', () => {
    const data = recording()
    delete (data.provenance as { runUrl?: string }).runUrl
    expect(() => parseIncidentList(data)).toThrow('link to the run')
  })

  it('refuses incidents that are not a list', () => {
    expect(() => parseIncidentList({ ...recording(), incidents: 'x' })).toThrow('incident list')
  })
})

describe('the recorded run of an incident', () => {
  const run = { kind: 'remediation', name: 'remediation run', url: 'https://github.com/o/r/actions/runs/2', commit: 'c2e037c' }
  const withRun = (r: unknown) => parseSummary({ ...row(), recorded: { cluster: 'c', scenario: 'C01', graded: true, outcome: 'correct', run: r } })

  it('reads the run: kind, name, link and commit', () => {
    expect(withRun(run).recorded?.run).toEqual(run)
  })
  it('is null when the recording has none', () => {
    expect(withRun(undefined).recorded?.run).toBeNull()
  })
  it.each([
    ['an unknown kind', { ...run, kind: 'weird' }],
    ['no link', { ...run, url: undefined }],
    ['no commit', { ...run, commit: 3 }],
  ])('refuses %s', (_what, bad) => {
    expect(() => withRun(bad)).toThrow('recorded run')
  })
})

describe('the committed recording (public/recorded/incidents.json)', () => {
  const file = JSON.parse(readFileSync(join(__dirname, '../../public/recorded/incidents.json'), 'utf8')) as unknown
  const list = parseIncidentList(file)

  it('parses, with the graded run behind it', () => {
    expect(list.provenance.kind).toBe('recording')
    expect(list.provenance.runUrl).toContain('/actions/runs/')
    expect(list.incidents).toHaveLength(23)
  })

  it('names the run every incident was recorded in: a GitHub Actions link, and which kind of run', () => {
    for (const i of list.incidents) {
      expect(i.recorded?.run?.url, i.id).toMatch(/^https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/actions\/runs\/\d+$/)
    }
    const kinds = list.incidents.map((i) => i.recorded?.run?.kind)
    expect(kinds.filter((k) => k === 'graded')).toHaveLength(18)
    expect(kinds.filter((k) => k === 'remediation')).toHaveLength(5)
  })

  it('is newest first, like the live list', () => {
    const times = list.incidents.map((i) => Date.parse(i.startedAt))
    expect(times).toEqual([...times].sort((a, b) => b - a))
  })

  it('carries the grader\'s verdict: 11 scored incidents (one of the 12 scenarios raised no alert), 2 correct, and says so', () => {
    const graded = list.incidents.filter((i) => i.recorded?.graded && i.recorded.run?.kind === 'graded') // the graded run only
    expect(graded).toHaveLength(11)
    expect(graded.filter((i) => i.recorded?.outcome === 'correct')).toHaveLength(2)
    expect(list.provenance.note).toContain('2 of 12')
  })

  it('never serves the tools\' raw output, as GraphQL does not either', () => {
    expect(JSON.stringify(file)).not.toContain('"detail"')
  })
})

describe('graphqlIncidents', () => {
  const connection = (nodes: unknown[], hasNextPage = false) => ({
    data: { incidents: { edges: nodes.map((node) => ({ node })), pageInfo: { hasNextPage } } },
  })
  const now = () => new Date('2026-12-17T10:00:00Z')

  it('asks for the lean list over POST /graphql and labels the answer live', async () => {
    const fetchFn = vi.fn().mockResolvedValue(jsonResponse(connection([row()], true)))
    const list = await graphqlIncidents('/graphql', fetchFn, now).load()
    expect(fetchFn).toHaveBeenCalledOnce()
    const [url, init] = fetchFn.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('/graphql')
    expect(init.method).toBe('POST')
    const body = JSON.parse(init.body as string) as { query: string; variables: { first: number } }
    expect(body.variables.first).toBe(50)
    expect(body.query).toContain('rootCauseSummary')
    expect(body.query).not.toContain('evidence') // the list stays small: the detail page asks for those
    expect(list.provenance).toMatchObject({ kind: 'live', capturedAt: '2026-12-17T10:00:00.000Z' })
    expect(list.hasMore).toBe(true)
    expect(list.incidents[0]?.status).toBe('investigating')
  })

  it('refreshes by itself: a new alarm should appear without a reload', () => {
    expect(graphqlIncidents('/graphql').refreshMs).toBeGreaterThan(0)
    expect(recordedIncidents('x').refreshMs).toBeUndefined()
  })

  it('turns GraphQL errors, a 429 and an answer without a connection into readable errors', async () => {
    await expect(graphqlIncidents('/g', vi.fn().mockResolvedValue(jsonResponse({ errors: [{ message: 'Internal error' }] }))).load()).rejects.toThrow('Internal error')
    const limited = new Response('', { status: 429, headers: { 'Retry-After': '7' } })
    await expect(graphqlIncidents('/g', vi.fn().mockResolvedValue(limited)).load()).rejects.toThrow('try again in 7 s')
    await expect(graphqlIncidents('/g', vi.fn().mockResolvedValue(jsonResponse({ data: { incidents: null } }))).load()).rejects.toThrow('no incidents connection')
  })

  it('refuses a row it cannot read instead of drawing nonsense', async () => {
    const fetchFn = vi.fn().mockResolvedValue(jsonResponse(connection([{ ...row(), status: 'EXPLODED' }])))
    await expect(graphqlIncidents('/g', fetchFn).load()).rejects.toThrow('unknown status')
  })
})

describe('recordedIncidents and the fallback', () => {
  it('reads the recording', async () => {
    const list = await recordedIncidents('r.json', vi.fn().mockResolvedValue(jsonResponse(recording()))).load()
    expect(list.incidents).toHaveLength(1)
  })

  it('says what the recording could not be read', async () => {
    await expect(recordedIncidents('r.json', vi.fn().mockResolvedValue(new Response('', { status: 404 }))).load()).rejects.toThrow('r.json answered 404')
  })

  it('falls back to the recording, still labelled as one, and says why the live list is missing', async () => {
    const live = { load: vi.fn().mockRejectedValue(new Error('/graphql answered 502')), refreshMs: 10_000 }
    const rec = recordedIncidents('r.json', vi.fn().mockResolvedValue(jsonResponse(recording())))
    const source = incidentsWithFallback(live, rec)
    const list = await source.load()
    expect(source.refreshMs).toBe(10_000)
    expect(list.provenance.kind).toBe('recording')
    expect(list.provenance.note).toContain('Live incidents unavailable (/graphql answered 502)')
  })

  it('uses the live list when it works and never touches the recording', async () => {
    const liveList = parseIncidentList(recording())
    const rec = { load: vi.fn() }
    const list = await incidentsWithFallback({ load: () => Promise.resolve(liveList) }, rec).load()
    expect(list).toBe(liveList)
    expect(rec.load).not.toHaveBeenCalled()
  })
})

describe('formatDuration', () => {
  it.each([
    [null, 'not resolved'],
    [0, '0 s'],
    [59, '59 s'],
    [60, '1 min'],
    [250, '4 min'],
    [3600, '1 h'],
    [7500, '2 h 5 min'],
  ])('%s -> %s', (seconds, words) => {
    expect(formatDuration(seconds)).toBe(words)
  })
})

describe('formatTime', () => {
  it('writes UTC to the minute', () => {
    expect(formatTime('2026-12-14T09:10:33+00:00')).toBe('2026-12-14 09:10 UTC')
  })
})
