import { capabilities, xsrfToken } from './auth'
import { parsePlan } from './incidentDetail'
import type { Loadable, Source } from './useSource'
import type { Viewer } from '../types/auth'
import type { Approval, RemediationPlan } from '../types/incidents'

export type { Approval }

// Answering the plan an incident waits on (Phase 10.2, ADR 0031). The agent's REST API has the two things GraphQL does
// not: the plan's id and whether it is still waiting for an answer.

export type Verb = 'approve' | 'reject'

const APPROVALS: readonly Approval[] = ['pending', 'approved', 'rejected']
const isObject = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v)
const toApproval = (v: unknown): Approval | undefined => APPROVALS.find((a) => a === v)

export interface PlanState {
  planId: string | null // names the plan an answer is about: a newer plan is refused, never approved blind
  approval: Approval | null // null: no plan, or a plan that needs no answer (NO_ACTION)
  plan: RemediationPlan | null // the plan this id belongs to
}

// What GET /api/incidents/{id} sends (agent/app/main.py `public`): `plan_id`, `approval` and `plan` among the rest
export function parsePlanState(data: unknown): PlanState {
  if (!isObject(data)) throw new Error('incident: not an object')
  const { plan_id: planId, approval } = data
  if (planId !== null && planId !== undefined && typeof planId !== 'string') throw new Error('incident: plan_id must be text')
  if (approval !== null && approval !== undefined && toApproval(approval) === undefined) {
    throw new Error(`incident: unknown approval ${JSON.stringify(approval)}`)
  }
  return { planId: planId ?? null, approval: toApproval(approval) ?? null, plan: parsePlan(data.plan) }
}

export const PLAN_STATE_REFRESH_MS = 5_000
const incidentUrl = (id: string): string => `/api/incidents/${encodeURIComponent(id)}`

export function planStateSource(id: string, fetchFn: typeof fetch = fetch): Source<PlanState> {
  return {
    refreshMs: PLAN_STATE_REFRESH_MS,
    async load() {
      const response = await fetchFn(incidentUrl(id), { headers: { Accept: 'application/json' } })
      if (!response.ok) throw new Error(`${incidentUrl(id)} answered ${String(response.status)}`)
      return parsePlanState(await response.json())
    },
  }
}

export type DecisionResult =
  | { ok: true; approval: Approval }
  | { ok: false; message: string } // said in words: what the person can do about it is part of the sentence

// The agent's sentence ("the plan is now abc: look at it again") when it sent one: FastAPI's {"detail": "..."}
async function detailOf(response: Response): Promise<string | null> {
  try {
    const body: unknown = await response.json()
    return isObject(body) && typeof body.detail === 'string' && body.detail !== '' ? body.detail : null
  } catch {
    return null // no body, or not JSON
  }
}

// POST .../approve or .../reject with the plan's id. A write through the gateway needs the XSRF header (ADR 0022); the
// gateway checks the ADMIN role and the agent checks the plan: this only says in words what each answered.
export async function sendDecision(
  incidentId: string,
  verb: Verb,
  planId: string,
  cookieHeader: string,
  fetchFn: typeof fetch = fetch,
): Promise<DecisionResult> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json', Accept: 'application/json' }
  const token = xsrfToken(cookieHeader)
  if (token) headers['X-XSRF-TOKEN'] = token
  let response: Response
  try {
    response = await fetchFn(`${incidentUrl(incidentId)}/${verb}`, { method: 'POST', headers, body: JSON.stringify({ plan_id: planId }) })
  } catch (error: unknown) {
    return { ok: false, message: `The gateway could not be reached (${error instanceof Error ? error.message : String(error)}). Nothing was sent.` }
  }
  if (response.ok) {
    const body: unknown = await response.json().catch(() => null)
    const approval = isObject(body) ? toApproval(body.approval) : undefined
    return { ok: true, approval: approval ?? (verb === 'approve' ? 'approved' : 'rejected') }
  }
  switch (response.status) {
    case 401:
      return { ok: false, message: 'You are not logged in, or your login ran out. Log in again.' }
    case 403:
      return { ok: false, message: 'Refused (403): only an admin can approve or reject. If you are one, reload the page and try again.' }
    case 404:
      return { ok: false, message: 'The agent has no such incident any more.' }
    case 409:
      return { ok: false, message: (await detailOf(response)) ?? 'The agent refused: the incident has moved on. Look at it again.' }
    case 429:
      return { ok: false, message: 'Too many requests. Wait a moment and try again.' }
    default:
      return { ok: false, message: `The gateway answered ${String(response.status)}. Nothing was changed that we know of.` }
  }
}

// The same plan? Compared by what runs (action, target, params), as the agent does for its plan id: risk and rationale
// are words about it. Used so a plan the admin was shown is the plan an answer names.
export function samePlan(a: RemediationPlan | null, b: RemediationPlan | null): boolean {
  if (a === null || b === null) return a === b
  return a.action === b.action && a.target === b.target && JSON.stringify(sortKeys(a.params)) === JSON.stringify(sortKeys(b.params))
}

function sortKeys(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(sortKeys)
  if (isObject(value)) return Object.fromEntries(Object.entries(value).sort(([x], [y]) => x.localeCompare(y)).map(([k, v]) => [k, sortKeys(v)]))
  return value
}

// What the panel shows. One value, decided here, so every case is a tested function and the component only draws it.
export type DecisionMode =
  | { kind: 'no-plan' }
  // the Pages build, or the live read failed over to the recording: nothing real to answer; what the recording kept
  // (the admin's answer, whether the shop recovered) is shown as history
  | { kind: 'recording'; approval: Approval | null; recovered: boolean | null }
  | { kind: 'loading' }
  | { kind: 'unreadable'; message: string }
  | { kind: 'no-answer-needed' } // a plan with no action (NO_ACTION)
  | { kind: 'decided'; approval: 'approved' | 'rejected' }
  | { kind: 'locked'; reason: 'checking' | 'unknown' | 'login' | 'not-admin' }
  | { kind: 'plan-moved' } // the plan on the page and the plan the agent holds differ: wait for the next read
  | { kind: 'ready'; planId: string }

export function decisionMode(input: {
  plan: RemediationPlan | null
  live: boolean
  state: Loadable<PlanState>
  viewer: Viewer
  recorded?: { approval: Approval | null; recovered: boolean | null } // what a recording kept; unused when live
}): DecisionMode {
  const { plan, live, state, viewer } = input
  if (plan === null) return { kind: 'no-plan' }
  if (!live) return { kind: 'recording', approval: input.recorded?.approval ?? null, recovered: input.recorded?.recovered ?? null }
  if (state.status === 'loading') return { kind: 'loading' }
  if (state.status === 'error') return { kind: 'unreadable', message: state.message }
  const { planId, approval, plan: held } = state.data
  if (approval === null) return { kind: 'no-answer-needed' }
  if (approval !== 'pending') return { kind: 'decided', approval }
  if (planId === null) return { kind: 'unreadable', message: 'The agent is waiting for an answer but sent no plan id.' }
  if (viewer.status === 'loading') return { kind: 'locked', reason: 'checking' }
  if (viewer.status === 'error') return { kind: 'locked', reason: 'unknown' }
  if (viewer.status === 'anonymous') return { kind: 'locked', reason: 'login' }
  if (!capabilities(viewer).approve) return { kind: 'locked', reason: 'not-admin' }
  if (!samePlan(plan, held)) return { kind: 'plan-moved' }
  return { kind: 'ready', planId }
}
