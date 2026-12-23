import { describe, expect, it, vi } from 'vitest'
import type { Me, Viewer } from '../types/auth'
import type { RemediationPlan } from '../types/incidents'
import { decisionMode, parsePlanState, planStateSource, samePlan, sendDecision, type PlanState } from './decision'

const plan = (over: Partial<RemediationPlan> = {}): RemediationPlan => ({
  action: 'SCALE_UP',
  target: 'order-service',
  params: { replicas: 3, step: 1 },
  risk: 'low',
  rationale: 'saturation: one more pod',
  ...over,
})
const waiting = (over: Partial<PlanState> = {}): PlanState => ({ planId: 'abc123def456', approval: 'pending', plan: plan(), ...over })
const ready = (data: PlanState) => ({ status: 'ready' as const, data })

const me = (roles: Me['roles']): Viewer => ({ status: 'user', me: { subject: 'github:octocat', roles, expiresAt: '2026-12-22T12:30:00Z' } })
const admin = me(['VIEWER', 'ADMIN'])

// A fake fetch that answers once, and remembers what it was asked
const answer = (status: number, body?: unknown, raw?: string) =>
  vi.fn<typeof fetch>(() => Promise.resolve(new Response(raw ?? (body === undefined ? null : JSON.stringify(body)), { status })))
const asFetch = (f: ReturnType<typeof answer>): typeof fetch => f

describe('parsePlanState', () => {
  it('reads a plan that waits for an answer', () => {
    const state = parsePlanState({ id: 'x', plan_id: 'abc123def456', approval: 'pending', plan: plan() })
    expect(state).toEqual(waiting())
  })

  it('reads an incident with no plan', () => {
    expect(parsePlanState({ plan_id: null, approval: null, plan: null })).toEqual({ planId: null, approval: null, plan: null })
    expect(parsePlanState({})).toEqual({ planId: null, approval: null, plan: null }) // fields left out
  })

  it.each([
    ['not an object', 'hello'],
    ['an array', []],
    ['an unknown approval', { plan_id: 'a', approval: 'maybe', plan: null }],
    ['a plan id that is not text', { plan_id: 7, approval: 'pending', plan: null }],
    ['a plan without a target', { plan_id: 'a', approval: 'pending', plan: { action: 'x', rationale: 'y', risk: 'low' } }],
  ])('refuses %s', (_name, data) => {
    expect(() => parsePlanState(data)).toThrow()
  })
})

describe('planStateSource', () => {
  it('reads the agent through the gateway and refreshes every few seconds', async () => {
    const fetchFn = answer(200, { plan_id: 'abc123def456', approval: 'pending', plan: plan() })
    const source = planStateSource('det-e1/odd id', asFetch(fetchFn))
    expect(source.refreshMs).toBe(5000)
    expect(await source.load()).toEqual(waiting())
    expect(fetchFn.mock.calls[0]?.[0]).toBe('/api/incidents/det-e1%2Fodd%20id')
  })

  it('throws when the gateway does not answer 200', async () => {
    await expect(planStateSource('x', asFetch(answer(502))).load()).rejects.toThrow('502')
  })
})

describe('sendDecision', () => {
  const cookie = 'a=b; XSRF-TOKEN=tok%3D1; opspilot_token=zzz'

  it('posts the plan id with the XSRF header and says what the agent answered', async () => {
    const fetchFn = answer(200, { approval: 'approved' })
    const result = await sendDecision('det-e1', 'approve', 'abc123def456', cookie, asFetch(fetchFn))
    expect(result).toEqual({ ok: true, approval: 'approved' })
    const [url, init] = fetchFn.mock.calls[0] ?? []
    expect(url).toBe('/api/incidents/det-e1/approve')
    expect(init?.method).toBe('POST')
    expect(init?.body).toBe('{"plan_id":"abc123def456"}')
    const headers = init?.headers as Record<string, string>
    expect(headers['X-XSRF-TOKEN']).toBe('tok=1') // decoded, as the gateway's cookie was encoded
    expect(headers['Content-Type']).toBe('application/json')
  })

  it('rejects through /reject', async () => {
    const fetchFn = answer(200, { approval: 'rejected' })
    expect(await sendDecision('det-e1', 'reject', 'p', cookie, asFetch(fetchFn))).toEqual({ ok: true, approval: 'rejected' })
    expect(fetchFn.mock.calls[0]?.[0]).toBe('/api/incidents/det-e1/reject')
  })

  it('sends no XSRF header when there is no cookie, and falls back to the verb when the body says nothing', async () => {
    const fetchFn = answer(200, undefined, 'not json')
    expect(await sendDecision('i', 'reject', 'p', '', asFetch(fetchFn))).toEqual({ ok: true, approval: 'rejected' })
    expect('X-XSRF-TOKEN' in ((fetchFn.mock.calls[0]?.[1]?.headers as Record<string, string> | undefined) ?? {})).toBe(false)
  })

  it('says a 403 is "only an admin" (a non-admin, or a stale security token)', async () => {
    const result = await sendDecision('i', 'approve', 'p', cookie, asFetch(answer(403, { title: 'Not allowed' })))
    expect(result.ok).toBe(false)
    if (!result.ok) expect(result.message).toMatch(/403.*only an admin/)
  })

  it('says a 401 means log in again', async () => {
    const result = await sendDecision('i', 'approve', 'p', cookie, asFetch(answer(401)))
    expect(!result.ok && result.message).toMatch(/log in again/i)
  })

  it('says a 404 means the incident is gone', async () => {
    const result = await sendDecision('i', 'approve', 'p', cookie, asFetch(answer(404, { detail: 'no incident i' })))
    expect(!result.ok && result.message).toMatch(/no such incident/)
  })

  it('shows the agent\'s own sentence for a 409, and a fallback when it sent none', async () => {
    const sentence = 'the plan is now fff000fff000: look at it again'
    const withDetail = await sendDecision('i', 'approve', 'p', cookie, asFetch(answer(409, { detail: sentence })))
    expect(withDetail).toEqual({ ok: false, message: sentence })
    const without = await sendDecision('i', 'approve', 'p', cookie, asFetch(answer(409, undefined, '<html>')))
    expect(!without.ok && without.message).toMatch(/moved on/)
  })

  it('says a 429 means wait', async () => {
    const result = await sendDecision('i', 'approve', 'p', cookie, asFetch(answer(429)))
    expect(!result.ok && result.message).toMatch(/Too many requests/)
  })

  it('reports any other status with its number', async () => {
    const result = await sendDecision('i', 'approve', 'p', cookie, asFetch(answer(502)))
    expect(!result.ok && result.message).toContain('502')
  })

  it('reports a network failure, and that nothing was sent', async () => {
    const fetchFn = vi.fn(() => Promise.reject(new Error('connection refused'))) as unknown as typeof fetch
    const result = await sendDecision('i', 'approve', 'p', cookie, fetchFn)
    expect(!result.ok && result.message).toMatch(/connection refused.*Nothing was sent/)
  })
})

describe('samePlan', () => {
  it('compares what runs, not the words, and not the order of params', () => {
    expect(samePlan(plan(), plan({ rationale: 'other words', risk: 'high' }))).toBe(true)
    expect(samePlan(plan(), plan({ params: { step: 1, replicas: 3 } }))).toBe(true)
  })
  it('tells a different action, target or param apart', () => {
    expect(samePlan(plan(), plan({ action: 'RESTART' }))).toBe(false)
    expect(samePlan(plan(), plan({ target: 'payment-service' }))).toBe(false)
    expect(samePlan(plan(), plan({ params: { replicas: 4, step: 1 } }))).toBe(false)
    expect(samePlan(plan({ params: { a: { x: 1, y: 2 } } }), plan({ params: { a: { y: 2, x: 1 } } }))).toBe(true)
  })
  it('knows nulls', () => {
    expect(samePlan(null, null)).toBe(true)
    expect(samePlan(plan(), null)).toBe(false)
    expect(samePlan(null, plan())).toBe(false)
  })
})

describe('decisionMode', () => {
  const live = { live: true, plan: plan(), viewer: admin }

  it('offers the answer only to an admin, for a live plan that waits, the same plan the page shows', () => {
    expect(decisionMode({ ...live, state: ready(waiting()) })).toEqual({ kind: 'ready', planId: 'abc123def456' })
  })

  it('offers nothing when there is no plan', () => {
    expect(decisionMode({ ...live, plan: null, state: ready(waiting()) })).toEqual({ kind: 'no-plan' })
  })

  it('offers nothing on a recording, even to an admin and even if the state says pending', () => {
    expect(decisionMode({ ...live, live: false, state: ready(waiting()) })).toEqual({ kind: 'recording', approval: null, recovered: null })
  })

  it('on a recording, carries what the recording kept (the admin\'s answer, the recovery) and still offers nothing', () => {
    const recorded = { approval: 'approved' as const, recovered: true }
    expect(decisionMode({ ...live, live: false, state: ready(waiting()), recorded })).toEqual({ kind: 'recording', approval: 'approved', recovered: true })
    expect(decisionMode({ ...live, live: false, state: { status: 'loading' }, recorded })).toMatchObject({ kind: 'recording' })
  })

  it('waits while the state loads and says when it can not be read', () => {
    expect(decisionMode({ ...live, state: { status: 'loading' } })).toEqual({ kind: 'loading' })
    expect(decisionMode({ ...live, state: { status: 'error', message: 'boom' } })).toEqual({ kind: 'unreadable', message: 'boom' })
  })

  it('says a plan with no action needs no answer', () => {
    expect(decisionMode({ ...live, state: ready(waiting({ approval: null, planId: null })) })).toEqual({ kind: 'no-answer-needed' })
  })

  it.each(['approved', 'rejected'] as const)('shows an answered plan as %s, whoever looks', (approval) => {
    for (const viewer of [admin, me(['VIEWER']), { status: 'anonymous' } as Viewer]) {
      expect(decisionMode({ ...live, viewer, state: ready(waiting({ approval })) })).toEqual({ kind: 'decided', approval })
    }
  })

  it('refuses a waiting plan with no id', () => {
    expect(decisionMode({ ...live, state: ready(waiting({ planId: null })) }).kind).toBe('unreadable')
  })

  it('locks the buttons for anyone who is not an admin, and says why', () => {
    const state = ready(waiting())
    expect(decisionMode({ ...live, viewer: { status: 'anonymous' }, state })).toEqual({ kind: 'locked', reason: 'login' })
    expect(decisionMode({ ...live, viewer: me(['VIEWER']), state })).toEqual({ kind: 'locked', reason: 'not-admin' })
    expect(decisionMode({ ...live, viewer: me(['VIEWER', 'ENGINEER']), state })).toEqual({ kind: 'locked', reason: 'not-admin' })
    expect(decisionMode({ ...live, viewer: { status: 'loading' }, state })).toEqual({ kind: 'locked', reason: 'checking' })
    expect(decisionMode({ ...live, viewer: { status: 'error', message: 'down' }, state })).toEqual({ kind: 'locked', reason: 'unknown' })
  })

  it('waits when the plan the agent holds is not the plan on the page (never approves a plan the admin did not see)', () => {
    const newer = waiting({ planId: 'fff000fff000', plan: plan({ target: 'payment-service' }) })
    expect(decisionMode({ ...live, state: ready(newer) })).toEqual({ kind: 'plan-moved' })
  })
})
