import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it, vi } from 'vitest'
import {
  alternatives,
  confidencePercent,
  graphqlIncident,
  groupBySource,
  incidentWithFallback,
  parseDetail,
  parseEvidence,
  parseHypothesis,
  recordedIncident,
  resolveCitations,
  stepLabel,
} from './incidentDetail'
import type { Evidence } from '../types/incidents'

const hypothesis = (id = 'h1', confidence = 0.9) => ({
  id,
  statement: 'the pool is exhausted',
  rootService: 'order-service',
  category: 'misconfigured_pool',
  confidence,
  supporting: ['metrics:aaa'],
  contradicting: [],
})
const evidence = (dataRef = 'metrics:aaa', source = 'METRICS') => ({
  source,
  summary: 'Hikari active 2 of 2',
  query: 'prometheus.query_promql({...})',
  dataRef,
  timestamp: '2026-12-14T09:10:00+00:00',
})
const incident = () => ({
  id: 'abc',
  severity: 'SEV1',
  status: 'DIAGNOSED',
  service: 'order-service',
  services: ['order-service'],
  startedAt: '2026-12-14T09:10:00+00:00',
  resolvedAt: null,
  mttrSeconds: null,
  rootCauseSummary: 'the pool is exhausted',
  blastRadius: ['api-gateway'],
  rootCause: hypothesis(),
  hypotheses: [hypothesis(), hypothesis('h2', 0.4)],
  evidence: [evidence()],
  timeline: [{ at: '2026-12-14T09:10:01+00:00', step: 'triage', summary: 'SEV1' }],
  plan: null,
})
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })

describe('parseDetail', () => {
  it('reads a GraphQL incident: enum names in upper case, a plan of null', () => {
    const d = parseDetail(incident())
    expect(d.status).toBe('diagnosed')
    expect(d.evidence[0]?.source).toBe('metrics')
    expect(d.rootCause?.id).toBe('h1')
    expect(d.plan).toBeNull()
    expect(d.blastRadius).toEqual(['api-gateway'])
  })

  it('reads an incident with nothing concluded yet', () => {
    const d = parseDetail({ ...incident(), rootCause: null, hypotheses: [], evidence: [], timeline: [], blastRadius: [] })
    expect(d.rootCause).toBeNull()
    expect(d.hypotheses).toEqual([])
  })

  it('reads a plan, params included', () => {
    const d = parseDetail({ ...incident(), plan: { action: 'RESTART_POD', target: 'order-service', params: { pods: 1 }, risk: 'low', rationale: 'r' } })
    expect(d.plan).toEqual({ action: 'RESTART_POD', target: 'order-service', params: { pods: 1 }, risk: 'low', rationale: 'r' })
  })

  it.each([
    ['hypotheses that are not a list', { ...incident(), hypotheses: 'x' }],
    ['a confidence above 1', { ...incident(), rootCause: hypothesis('h1', 1.5) }],
    ['a confidence that is NaN', { ...incident(), rootCause: hypothesis('h1', NaN) }],
    ['evidence from an unknown source', { ...incident(), evidence: [evidence('x', 'TAROT')] }],
    ['evidence without a query', { ...incident(), evidence: [{ ...evidence(), query: undefined }] }],
    ['a timeline entry without a step', { ...incident(), timeline: [{ at: 'x', summary: 's' }] }],
    ['a plan with an unknown risk', { ...incident(), plan: { action: 'a', target: 't', params: {}, risk: 'yolo', rationale: 'r' } }],
    ['a blast radius that is not names', { ...incident(), blastRadius: [3] }],
  ])('rejects %s', (_name, data) => {
    expect(() => parseDetail(data)).toThrow()
  })

  it('keeps the recorded truth of the summary', () => {
    const d = parseDetail({ ...incident(), recorded: { cluster: 'c', scenario: 'C06', graded: true, outcome: 'wrong' } })
    expect(d.recorded?.scenario).toBe('C06')
  })
})

describe('parseHypothesis / parseEvidence', () => {
  it('accepts a confidence of exactly 0 and exactly 1', () => {
    expect(parseHypothesis(hypothesis('a', 0)).confidence).toBe(0)
    expect(parseHypothesis(hypothesis('a', 1)).confidence).toBe(1)
  })
  it('accepts a lower-case source (the recording)', () => {
    expect(parseEvidence(evidence('x', 'k8s')).source).toBe('k8s')
  })
})

describe('the committed recording (public/recorded/incidents.json)', () => {
  const file = JSON.parse(readFileSync(join(__dirname, '../../public/recorded/incidents.json'), 'utf8')) as { incidents: unknown[] }
  const all = file.incidents.map(parseDetail)

  it('parses every incident in full', () => {
    expect(all).toHaveLength(18)
  })

  it('every citation of every hypothesis points at evidence the incident holds: the agent\'s claims are checkable', () => {
    for (const incident of all) {
      for (const h of incident.hypotheses) {
        for (const c of resolveCitations([...h.supporting, ...h.contradicting], incident.evidence)) {
          expect(c.evidence, `${incident.id} ${h.id} cites ${c.ref}`).not.toBeNull()
        }
      }
    }
  })

  it('the chosen root cause is one of the hypotheses', () => {
    for (const incident of all) {
      if (incident.rootCause) expect(incident.hypotheses.map((h) => h.id)).toContain(incident.rootCause.id)
    }
  })
})

describe('graphqlIncident', () => {
  it('asks for one incident by id and labels the answer live', async () => {
    const fetchFn = vi.fn().mockResolvedValue(json({ data: { incident: incident() } }))
    const view = await graphqlIncident('/graphql', 'abc', fetchFn, () => new Date('2026-12-17T10:00:00Z')).load()
    const [, init] = fetchFn.mock.calls[0] as [string, RequestInit]
    const body = JSON.parse(init.body as string) as { query: string; variables: { id: string } }
    expect(body.variables).toEqual({ id: 'abc' })
    expect(body.query).toContain('evidence {')
    expect(body.query).toContain('timeline {')
    expect(view.provenance).toMatchObject({ kind: 'live', capturedAt: '2026-12-17T10:00:00.000Z' })
    expect(view.incident.id).toBe('abc')
  })

  it('polls while the page is open: the stream of 12.6c', () => {
    expect(graphqlIncident('/g', 'abc').refreshMs).toBeGreaterThan(0)
  })

  it('says when the agent has no such incident', async () => {
    await expect(graphqlIncident('/g', 'nope', vi.fn().mockResolvedValue(json({ data: { incident: null } }))).load()).rejects.toThrow('no incident nope')
  })
})

describe('recordedIncident and the fallback', () => {
  const listFile = () => ({
    provenance: { kind: 'recording', capturedAt: '2026-12-16T14:34:47Z', note: 'n', runUrl: 'https://example.test/run' },
    incidents: [incident()],
  })

  it('finds the incident in the recording', async () => {
    const view = await recordedIncident('r.json', 'abc', vi.fn().mockResolvedValue(json(listFile()))).load()
    expect(view.incident.id).toBe('abc')
    expect(view.provenance.kind).toBe('recording')
  })

  it('says when the recording does not have it', async () => {
    await expect(recordedIncident('r.json', 'zzz', vi.fn().mockResolvedValue(json(listFile()))).load()).rejects.toThrow('no incident zzz')
  })

  it('falls back to the recording, labelled, with the reason', async () => {
    const live = { load: vi.fn().mockRejectedValue(new Error('/graphql answered 502')), refreshMs: 5000 }
    const rec = recordedIncident('r.json', 'abc', vi.fn().mockResolvedValue(json(listFile())))
    const view = await incidentWithFallback(live, rec).load()
    expect(view.provenance.kind).toBe('recording')
    expect(view.provenance.note).toContain('Live incident unavailable (/graphql answered 502)')
  })

  it('gives both reasons when neither has it', async () => {
    const live = { load: vi.fn().mockRejectedValue(new Error('the agent has no incident abc')) }
    const rec = { load: vi.fn().mockRejectedValue(new Error('the recording has no incident abc')) }
    await expect(incidentWithFallback(live, rec).load()).rejects.toThrow('the agent has no incident abc; the recording has no incident abc')
  })

  it('does not touch the recording when live works', async () => {
    const view = { provenance: { kind: 'live' as const, capturedAt: 'x', note: 'n' }, incident: parseDetail(incident()) }
    const rec = { load: vi.fn() }
    expect(await incidentWithFallback({ load: () => Promise.resolve(view) }, rec).load()).toBe(view)
    expect(rec.load).not.toHaveBeenCalled()
  })
})

describe('what the page shows', () => {
  const ev = (dataRef: string, source: Evidence['source']): Evidence => ({ ...parseEvidence(evidence(dataRef)), source })

  it('resolves citations and marks one that points at nothing', () => {
    const found = resolveCitations(['a', 'b'], [ev('a', 'logs')])
    expect(found[0]?.evidence?.dataRef).toBe('a')
    expect(found[1]).toEqual({ ref: 'b', evidence: null })
  })

  it('groups evidence by source in a fixed order and leaves empty sources out', () => {
    const groups = groupBySource([ev('1', 'traces'), ev('2', 'logs'), ev('3', 'traces')])
    expect(groups.map((g) => [g.source, g.items.length])).toEqual([
      ['logs', 1],
      ['traces', 2],
    ])
  })

  it('lists the hypotheses that were not chosen, strongest first', () => {
    const d = parseDetail({ ...incident(), hypotheses: [hypothesis('h1', 0.9), hypothesis('h2', 0.2), hypothesis('h3', 0.6)] })
    expect(alternatives(d).map((h) => h.id)).toEqual(['h3', 'h2'])
  })

  it('treats every hypothesis as an alternative when none was chosen', () => {
    const d = parseDetail({ ...incident(), rootCause: null, hypotheses: [hypothesis('h1', 0.3)] })
    expect(alternatives(d).map((h) => h.id)).toEqual(['h1'])
  })

  it.each([
    [0.9, '90 %'],
    [0.855, '86 %'],
    [0, '0 %'],
    [1, '100 %'],
  ])('confidence %s -> %s', (c, words) => {
    expect(confidencePercent(c)).toBe(words)
  })

  it('names a graph step', () => {
    expect(stepLabel('triage')).toBe('Triage')
    expect(stepLabel('dependency_analysis')).toBe('Dependency analysis')
  })
})
