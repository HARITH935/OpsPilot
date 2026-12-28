import type { Viewer } from '../types/auth'
import type { Lab, LiveRun, RunState } from '../types/live'
import { capabilities, xsrfToken } from './auth'
import { isObject, postGraphql } from './healthSource'
import type { Loadable, Source } from './useSource'

// "Break it yourself" (step 12.7, ADR 0040): what the live lab is doing, and the request that starts a fault. The rules
// (login, one fault at a time, one start per person every 10 minutes) are the gateway's and the Chaos API's: this page
// only says in words what they answered.

const STATES: readonly RunState[] = ['checking', 'broken', 'recovering', 'done', 'failed']

const time = (value: unknown, what: string): string => {
  if (typeof value !== 'string' || Number.isNaN(Date.parse(value))) throw new Error(`live run: ${what} is not a time`)
  return value
}
const timeOrNull = (value: unknown, what: string): string | null => (value === null || value === undefined ? null : time(value, what))

export function parseRun(data: unknown): LiveRun {
  if (!isObject(data)) throw new Error('live run: not an object')
  const { id, scenario, name } = data
  if (typeof id !== 'string' || id === '' || typeof scenario !== 'string' || typeof name !== 'string') {
    throw new Error('live run: needs id, scenario and name')
  }
  const state = STATES.find((s) => s === data.state)
  if (!state) throw new Error(`live run: unknown state ${JSON.stringify(data.state)}`)
  return {
    id,
    scenario,
    name,
    state,
    startedAt: time(data.started_at, 'started_at'),
    faultInAt: timeOrNull(data.fault_in_at, 'fault_in_at'),
    faultOutAt: timeOrNull(data.fault_out_at, 'fault_out_at'),
    repaired: data.repaired === true,
    problem: typeof data.problem === 'string' ? data.problem : null,
  }
}

export function parseLab(data: unknown): Lab {
  if (!isObject(data) || !Array.isArray(data.scenarios)) throw new Error('live lab: scenarios must be a list')
  const scenarios = data.scenarios.map((s: unknown) => {
    if (!isObject(s) || typeof s.id !== 'string' || typeof s.name !== 'string') throw new Error('live lab: a scenario needs id and name')
    return { id: s.id, name: s.name }
  })
  return { scenarios, run: data.run === null || data.run === undefined ? null : parseRun(data.run) }
}

const LAB_URL = '/api/chaos'
export const LAB_REFRESH_MS = 5_000

export function labSource(fetchFn: typeof fetch = fetch): Source<Lab> {
  return {
    refreshMs: LAB_REFRESH_MS,
    async load() {
      const response = await fetchFn(LAB_URL, { headers: { Accept: 'application/json' } })
      if (!response.ok) throw new Error(`${LAB_URL} answered ${String(response.status)}`)
      return parseLab(await response.json())
    },
  }
}

export type StartResult = { ok: true; run: LiveRun } | { ok: false; message: string }

// The refusal's own sentence (Problem Details, RFC 9457): "You started one already. Try again in 7 min."
async function detailOf(response: Response): Promise<string | null> {
  try {
    const body: unknown = await response.json()
    return isObject(body) && typeof body.detail === 'string' && body.detail !== '' ? body.detail : null
  } catch {
    return null // no body, or not JSON
  }
}

// A write through the gateway with the login cookie needs the XSRF header (ADR 0022), as an approval does
export async function startRun(scenario: string, cookieHeader: string, fetchFn: typeof fetch = fetch): Promise<StartResult> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json', Accept: 'application/json' }
  const token = xsrfToken(cookieHeader)
  if (token) headers['X-XSRF-TOKEN'] = token
  let response: Response
  try {
    response = await fetchFn(`${LAB_URL}/runs`, { method: 'POST', headers, body: JSON.stringify({ scenario }) })
  } catch (error: unknown) {
    return { ok: false, message: `The gateway could not be reached (${error instanceof Error ? error.message : String(error)}).` }
  }
  if (response.ok) {
    try {
      return { ok: true, run: parseRun(await response.json()) }
    } catch {
      return { ok: false, message: 'The live lab answered something this page can’t read. If the fault went in, it shows above.' }
    }
  }
  switch (response.status) {
    case 401:
      return { ok: false, message: 'You are not logged in, or your login ran out. Log in again.' }
    case 403:
      return { ok: false, message: 'Refused (403): this fault is not open to visitors, or this page is out of date. Reload it and try again.' }
    case 409:
      return { ok: false, message: (await detailOf(response)) ?? 'Another fault is in. One fault at a time.' }
    case 429:
      return { ok: false, message: (await detailOf(response)) ?? 'One run per person every 10 minutes. Try again later.' }
    case 503:
      return { ok: false, message: 'The live lab can’t be reached right now. Nothing was broken.' }
    case 504:
      return { ok: false, message: 'The live lab did not answer in time. If the fault went in, it shows above.' }
    default:
      return { ok: false, message: (await detailOf(response)) ?? `The gateway answered ${String(response.status)}. Nothing was broken that we know of.` }
  }
}

export const isGoing = (run: LiveRun): boolean => run.state !== 'done' && run.state !== 'failed'

// Is the button on, and what stands beside it? Always a reason, never just a greyed button.
export function breakItState(viewer: Viewer, replayMode: boolean, lab: Loadable<Lab>, scenarioId: string): { enabled: boolean; reason: string } {
  const off = (reason: string) => ({ enabled: false, reason })
  if (replayMode) return off('This public page has no cluster behind it (ADR 0016): replay a recorded run instead.')
  if (viewer.status === 'loading' || lab.status === 'loading') return off('Checking who you are and whether the live lab is there…')
  if (viewer.status === 'error') return off('The gateway did not answer, so login can not be checked.')
  if (lab.status === 'error') return off('There is no live lab behind this gateway right now: replay a recorded run instead.')
  if (!lab.data.scenarios.some((s) => s.id === scenarioId)) return off('The live lab does not offer this one: replay a recorded run instead.')
  if (!capabilities(viewer).breakIt) return off('Log in with GitHub to break it yourself (one run per person every 10 minutes).')
  if (lab.data.run && isGoing(lab.data.run)) return off(`“${lab.data.run.name}” is running now. One fault at a time.`)
  return { enabled: true, reason: 'This really breaks the running test shop, until a fix is approved or its time is up. One run per person every 10 minutes.' }
}

// The Pages build has no lab to ask (ADR 0016)
export const noLab: Source<Lab> = { load: () => Promise.reject(new Error('a recording has no live lab')) }

// What the run is doing, for everybody who looks. `incidentId`: OpsPilot has noticed.
export function runWords(run: LiveRun, incidentId: string | null): string {
  switch (run.state) {
    case 'checking':
      return 'Making sure the shop is calm before the fault goes in.'
    case 'broken':
      return incidentId === null
        ? 'The fault is in. OpsPilot has not been told: its detector has to notice by itself, which usually takes a minute or two.'
        : 'The fault is in, and OpsPilot has noticed. It is working out what broke.'
    case 'recovering':
      return run.repaired
        ? 'The approved fix took the fault out. Waiting until the shop is healthy again.'
        : 'The fault is out. Waiting until the shop is healthy again.'
    case 'done':
      return run.repaired ? 'Over: the approved fix repaired the shop.' : 'Over: the fault is out again without an approved fix, and the shop is healthy.'
    case 'failed':
      return run.problem ?? 'The run did not go as planned. The fault is taken out again.'
  }
}

// The run to show: what the lab says, or the one this visitor just started and the lab's next answer will hold
export function newest(a: LiveRun | null, b: LiveRun | null): LiveRun | null {
  if (a === null || b === null) return a ?? b
  return Date.parse(b.startedAt) > Date.parse(a.startedAt) ? b : a
}

export interface RunStep {
  words: string
  at: string | null
  state: 'done' | 'now' | 'later'
}

// The run as five steps. A step without a time says so by having none; nothing is guessed.
export function runSteps(run: LiveRun, incidentId: string | null): RunStep[] {
  const over = !isGoing(run)
  const broken = run.faultInAt !== null
  const out = run.faultOutAt !== null
  const step = (words: string, done: boolean, now: boolean, at: string | null = null): RunStep => ({
    words,
    at,
    state: done ? 'done' : now && !over ? 'now' : 'later',
  })
  return [
    step('Shop is calm', broken, !broken),
    step('Fault goes in', broken, false, run.faultInAt),
    step('OpsPilot notices', incidentId !== null, broken && !out),
    step(run.repaired ? 'Repaired by the approved fix' : 'Fault goes out', out, broken && incidentId !== null, run.faultOutAt),
    step('Shop is healthy', run.state === 'done', out),
  ]
}

// ── Which incident did the fault raise? ────────────────────────────────────────────────────────────────────────────

export interface Alarmed {
  id: string
  startedAt: string
  lastAlertAt: string
}

const LATE_ALARM_MS = 120_000 // an alarm this soon after the fault went out is still about it (the grader's rule, ADR 0023)

// The first incident with an alarm since the fault went in. Not "the first that started since": an alarm within five
// minutes of another joins its incident, so when the shop had alarmed just before, the fault's alarms land in that one.
export function incidentOf(run: LiveRun, incidents: Alarmed[]): string | null {
  if (run.faultInAt === null) return null
  const from = Date.parse(run.faultInAt)
  const until = run.faultOutAt === null ? Infinity : Date.parse(run.faultOutAt) + LATE_ALARM_MS
  const raised = incidents
    .filter((i) => Date.parse(i.lastAlertAt) >= from && Date.parse(i.startedAt) <= until)
    .sort((a, b) => Date.parse(a.startedAt) - Date.parse(b.startedAt))
  return raised[0]?.id ?? null
}

const ALARMED_QUERY = '{ incidents(first: 10) { edges { node { id startedAt lastAlertAt } } } }'
export const ALARMED_REFRESH_MS = 5_000

// Asks the agent itself, never the recording: a recorded incident must not pass for the one a visitor just caused
export function incidentOfRun(run: LiveRun, fetchFn: typeof fetch = fetch): Source<string | null> {
  return {
    refreshMs: isGoing(run) ? ALARMED_REFRESH_MS : undefined,
    async load() {
      if (run.faultInAt === null) return null // nothing broken yet, so nothing to ask
      const data = await postGraphql('/graphql', ALARMED_QUERY, undefined, fetchFn)
      if (!isObject(data.incidents) || !Array.isArray(data.incidents.edges)) throw new Error('incidents: the answer has no list')
      const alarmed = data.incidents.edges.map((edge: unknown): Alarmed => {
        const node = isObject(edge) ? edge.node : null
        if (!isObject(node) || typeof node.id !== 'string') throw new Error('incidents: an incident has no id')
        return { id: node.id, startedAt: time(node.startedAt, 'startedAt'), lastAlertAt: time(node.lastAlertAt, 'lastAlertAt') }
      })
      return incidentOf(run, alarmed)
    },
  }
}
