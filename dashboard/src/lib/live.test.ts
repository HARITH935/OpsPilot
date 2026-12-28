import { describe, expect, it, vi } from 'vitest'
import type { Viewer } from '../types/auth'
import type { Lab, LiveRun } from '../types/live'
import {
  breakItState,
  incidentOf,
  incidentOfRun,
  isGoing,
  labSource,
  newest,
  noLab,
  parseLab,
  parseRun,
  runSteps,
  runWords,
  startRun,
  type Alarmed,
} from './live'
import type { Loadable } from './useSource'

// As chaos/opspilot_chaos/api.py sends it
const wire = (over: Record<string, unknown> = {}) => ({
  id: 'c05-1798434000',
  scenario: 'C05',
  name: 'Bad deploy',
  state: 'broken',
  started_at: '2026-12-28T10:00:00Z',
  fault_in_at: '2026-12-28T10:00:20Z',
  fault_out_at: null,
  repaired: false,
  problem: null,
  ...over,
})
const run = (over: Partial<LiveRun> = {}): LiveRun => ({ ...parseRun(wire()), ...over })
const json = (body: unknown, status = 200, headers: Record<string, string> = {}) => new Response(JSON.stringify(body), { status, headers })
const problem = (status: number, detail: string) => json({ type: 'about:blank', title: 't', status, detail }, status)

describe('parseLab', () => {
  it('reads what may be broken and the run that is going', () => {
    const lab = parseLab({ scenarios: [{ id: 'C05', name: 'Bad deploy' }], run: wire() })
    expect(lab.scenarios).toEqual([{ id: 'C05', name: 'Bad deploy' }])
    expect(lab.run).toMatchObject({ scenario: 'C05', state: 'broken', faultInAt: '2026-12-28T10:00:20Z', faultOutAt: null })
  })
  it('knows that nobody broke anything yet', () => {
    expect(parseLab({ scenarios: [], run: null }).run).toBeNull()
  })
  it.each([
    ['not an object', 'x'],
    ['no list of scenarios', { run: null }],
    ['a scenario with no name', { scenarios: [{ id: 'C05' }], run: null }],
    ['a run in a state this page does not know', { scenarios: [], run: wire({ state: 'on fire' }) }],
    ['a run with a time that is none', { scenarios: [], run: wire({ started_at: 'soon' }) }],
    ['a run with no id', { scenarios: [], run: wire({ id: '' }) }],
  ])('refuses %s', (_name, data) => {
    expect(() => parseLab(data)).toThrow()
  })
})

describe('labSource', () => {
  it('asks the gateway again every 5 seconds', async () => {
    const fetchFn = vi.fn().mockResolvedValue(json({ scenarios: [], run: null }))
    const source = labSource(fetchFn)
    expect(source.refreshMs).toBe(5000)
    expect(await source.load()).toEqual({ scenarios: [], run: null })
    expect(fetchFn.mock.calls[0]?.[0]).toBe('/api/chaos')
  })
  it('says what the gateway answered when there is no lab behind it', async () => {
    await expect(labSource(vi.fn().mockResolvedValue(json({}, 503))).load()).rejects.toThrow('/api/chaos answered 503')
  })
  it('the Pages build asks nobody', async () => {
    await expect(noLab.load()).rejects.toThrow('no live lab')
    expect(noLab.refreshMs).toBeUndefined()
  })
})

describe('breakItState: on only when a press would work, and always with a reason', () => {
  const anonymous: Viewer = { status: 'anonymous' }
  const user: Viewer = { status: 'user', me: { subject: 'github:octocat', roles: ['VIEWER'], expiresAt: '2026-12-28T10:30:00Z' } }
  const ready = (over: Partial<Lab> = {}): Loadable<Lab> => ({
    status: 'ready',
    data: { scenarios: [{ id: 'C05', name: 'Bad deploy' }], run: null, ...over },
  })
  const noAnswer: Loadable<Lab> = { status: 'error', message: '/api/chaos answered 503' }

  it('any logged-in person may break a scenario the lab offers: no admin needed', () => {
    const state = breakItState(user, false, ready(), 'C05')
    expect(state.enabled).toBe(true)
    expect(state.reason).toContain('really breaks')
  })
  it('a run that is over does not stand in the way', () => {
    expect(breakItState(user, false, ready({ run: run({ state: 'done' }) }), 'C05').enabled).toBe(true)
    expect(breakItState(user, false, ready({ run: run({ state: 'failed' }) }), 'C05').enabled).toBe(true)
  })
  it.each<[string, Viewer, boolean, Loadable<Lab>, string]>([
    ['the Pages build', anonymous, true, noAnswer, 'no cluster'],
    ['the Pages build, even with a login', user, true, ready(), 'no cluster'],
    ['a visitor who is not logged in', anonymous, false, ready(), 'Log in with GitHub'],
    ['while it is still asking who you are', { status: 'loading' }, false, ready(), 'Checking'],
    ['while it is still asking the lab', user, false, { status: 'loading' }, 'Checking'],
    ['when the gateway does not answer', { status: 'error', message: 'x' }, false, ready(), 'did not answer'],
    ['when there is no lab: logging in would not help', anonymous, false, noAnswer, 'no live lab'],
    ['a scenario the lab does not offer', user, false, ready({ scenarios: [] }), 'does not offer'],
    ['while another fault is in', user, false, ready({ run: run({ name: 'Crash loop' }) }), '“Crash loop” is running now'],
    ['while the shop recovers', user, false, ready({ run: run({ state: 'recovering' }) }), 'One fault at a time'],
  ])('off: %s', (_name, viewer, replayMode, lab, words) => {
    const state = breakItState(viewer, replayMode, lab, 'C05')
    expect(state.enabled).toBe(false)
    expect(state.reason).toContain(words)
  })
})

describe('startRun', () => {
  it('sends the scenario with the XSRF header and gives back the run', async () => {
    const fetchFn = vi.fn<typeof fetch>().mockResolvedValue(json(wire({ state: 'checking', fault_in_at: null }), 202))
    const answer = await startRun('C05', 'a=b; XSRF-TOKEN=abc%3D', fetchFn)
    expect(answer).toMatchObject({ ok: true, run: { scenario: 'C05', state: 'checking', faultInAt: null } })
    const [url, init] = fetchFn.mock.calls[0] ?? []
    expect(url).toBe('/api/chaos/runs')
    expect(init?.method).toBe('POST')
    expect(init?.headers).toMatchObject({ 'X-XSRF-TOKEN': 'abc=' })
    expect(init?.body).toBe('{"scenario":"C05"}')
  })
  it.each([
    [401, 'send it as Authorization: Bearer', 'Log in again'], // the gateway's sentence is for programs, not for people
    [403, 'needs the X-XSRF-TOKEN header', 'Reload it'],
    [409, '"Bad deploy" is going right now. One fault at a time.', '"Bad deploy" is going right now'],
    [429, 'You started one already. Try again in 7 min.', 'Try again in 7 min.'],
    [503, 'x', 'Nothing was broken'],
    [504, 'x', 'If the fault went in, it shows above'], // too slow to answer is not "nothing happened"
    [500, 'boom', 'boom'],
  ])('says in words what a %i means', async (status, detail, words) => {
    const answer = await startRun('C05', '', vi.fn().mockResolvedValue(problem(status, detail)))
    expect(answer.ok).toBe(false)
    expect(answer.ok ? '' : answer.message).toContain(words)
  })
  it.each([409, 429, 500])('has words of its own when a %i comes without any', async (status) => {
    const answer = await startRun('C05', '', vi.fn().mockResolvedValue(new Response('<html>', { status })))
    expect(answer.ok ? '' : answer.message).not.toBe('')
  })
  it('says so when the gateway can not be reached', async () => {
    const answer = await startRun('C05', '', vi.fn().mockRejectedValue(new Error('offline')))
    expect(answer).toEqual({ ok: false, message: 'The gateway could not be reached (offline).' })
  })
  it('does not call an unreadable yes a no: the fault may be in', async () => {
    const answer = await startRun('C05', '', vi.fn().mockResolvedValue(json({}, 202)))
    expect(answer.ok ? '' : answer.message).toContain('If the fault went in')
  })
})

describe('incidentOf: the incident a fault raised', () => {
  const at = (clock: string) => `2026-12-28T${clock}Z`
  const incident = (id: string, startedAt: string, lastAlertAt = startedAt): Alarmed => ({ id, startedAt: at(startedAt), lastAlertAt: at(lastAlertAt) })

  it('is none before the fault is in, or before anything alarmed', () => {
    expect(incidentOf(run({ faultInAt: null }), [incident('a', '10:01:00')])).toBeNull()
    expect(incidentOf(run(), [])).toBeNull()
  })
  it('is not one from before the fault', () => {
    expect(incidentOf(run(), [incident('old', '09:40:00')])).toBeNull()
  })
  it('is the first that alarmed after the fault went in', () => {
    expect(incidentOf(run(), [incident('second', '10:09:00'), incident('first', '10:01:10'), incident('old', '09:40:00')])).toBe('first')
  })
  it('is the older incident when the alarm joined it: the shop had alarmed just before', () => {
    expect(incidentOf(run(), [incident('joined', '09:58:00', '10:01:10')])).toBe('joined')
  })
  it('counts an alarm up to two minutes after the fault went out, and no later', () => {
    const over = run({ state: 'done', faultOutAt: at('10:05:00') })
    expect(incidentOf(over, [incident('late', '10:06:50')])).toBe('late')
    expect(incidentOf(over, [incident('another', '10:07:10')])).toBeNull()
  })
})

describe('incidentOfRun', () => {
  const answer = (edges: unknown) => json({ data: { incidents: { edges } } })

  it('asks the agent for the newest alarms, again and again while the run is going', async () => {
    const fetchFn = vi.fn<typeof fetch>().mockResolvedValue(
      answer([{ node: { id: 'x', startedAt: '2026-12-28T10:01:00Z', lastAlertAt: '2026-12-28T10:01:00Z' } }]),
    )
    const source = incidentOfRun(run(), fetchFn)
    expect(source.refreshMs).toBe(5000)
    expect(await source.load()).toBe('x')
    expect(fetchFn.mock.calls[0]?.[0]).toBe('/graphql')
  })
  it('asks once when the run is over, and not at all before the fault is in', async () => {
    const fetchFn = vi.fn<typeof fetch>()
    expect(incidentOfRun(run({ state: 'done' }), fetchFn).refreshMs).toBeUndefined()
    expect(await incidentOfRun(run({ state: 'checking', faultInAt: null }), fetchFn).load()).toBeNull()
    expect(fetchFn).not.toHaveBeenCalled()
  })
  it.each([
    ['no list', json({ data: { incidents: null } })],
    ['an incident with no id', answer([{ node: { startedAt: '2026-12-28T10:01:00Z', lastAlertAt: '2026-12-28T10:01:00Z' } }])],
    ['an incident with no time', answer([{ node: { id: 'x', startedAt: '2026-12-28T10:01:00Z' } }])],
  ])('refuses %s', async (_name, response) => {
    await expect(incidentOfRun(run(), vi.fn().mockResolvedValue(response)).load()).rejects.toThrow()
  })
})

describe('newest: the run to show', () => {
  const older = run({ id: 'older' })
  const newer = run({ id: 'newer', startedAt: '2026-12-28T10:20:00Z' })
  it('is the later of the two, whichever side it comes from', () => {
    expect(newest(older, newer)?.id).toBe('newer')
    expect(newest(newer, older)?.id).toBe('newer')
  })
  it('is the one there is', () => {
    expect(newest(null, older)?.id).toBe('older')
    expect(newest(older, null)?.id).toBe('older')
    expect(newest(null, null)).toBeNull()
  })
  it('is the lab’s own word about the same run: it knows how far it is', () => {
    expect(newest(run({ state: 'recovering' }), run({ state: 'checking' }))?.state).toBe('recovering')
  })
})

describe('what a visitor reads about a run', () => {
  const words = (r: LiveRun, incidentId: string | null = null) => runSteps(r, incidentId).map((s) => `${s.words}: ${s.state}`)

  it('before the fault: only the calm shop is being checked', () => {
    const checking = run({ state: 'checking', faultInAt: null })
    expect(runWords(checking, null)).toContain('calm')
    expect(words(checking)).toEqual([
      'Shop is calm: now', 'Fault goes in: later', 'OpsPilot notices: later', 'Fault goes out: later', 'Shop is healthy: later',
    ])
  })
  it('with the fault in, says that OpsPilot has not been told', () => {
    expect(runWords(run(), null)).toContain('has not been told')
    expect(words(run())).toEqual([
      'Shop is calm: done', 'Fault goes in: done', 'OpsPilot notices: now', 'Fault goes out: later', 'Shop is healthy: later',
    ])
  })
  it('once it noticed, waits for the fault to go out', () => {
    expect(runWords(run(), 'x')).toContain('has noticed')
    expect(words(run(), 'x')[3]).toBe('Fault goes out: now')
  })
  it('gives the credit to who took the fault out', () => {
    const out = { state: 'recovering' as const, faultOutAt: '2026-12-28T10:07:00Z' }
    expect(runWords(run({ ...out, repaired: true }), 'x')).toContain('approved fix')
    expect(words(run({ ...out, repaired: true }), 'x').slice(3)).toEqual(['Repaired by the approved fix: done', 'Shop is healthy: now'])
    expect(runWords(run(out), 'x')).toMatch(/^The fault is out\./)
    expect(words(run(out), 'x')[3]).toBe('Fault goes out: done')
  })
  it('never ticks a step that did not happen: a fault nobody noticed, a run that failed', () => {
    const missed = run({ state: 'done', faultOutAt: '2026-12-28T10:20:20Z' })
    expect(words(missed)[2]).toBe('OpsPilot notices: later')
    expect(runWords(missed, null)).toContain('without an approved fix')
    const failed = run({ state: 'failed', faultInAt: null, problem: 'Nothing was broken: the shop was not quiet.' })
    expect(words(failed).every((w) => w.endsWith('later'))).toBe(true)
    expect(runWords(failed, null)).toBe('Nothing was broken: the shop was not quiet.')
  })
  it('knows when a run is over', () => {
    expect((['checking', 'broken', 'recovering', 'done', 'failed'] as const).map((state) => isGoing(run({ state })))).toEqual([true, true, true, false, false])
  })
})
