import { readFileSync } from 'node:fs'
import { createServer, type IncomingMessage, type ServerResponse } from 'node:http'
import { join } from 'node:path'

// A stand-in for everything behind the page: the gateway, the Chaos API and the agent, so that the browser test
// (break-it.live.ts) also runs on every pull request, in a minute, without a cluster. The same test runs against the
// real ones in the chaos workflow. It plays back the recorded run of C05 (20 Dec), fast: a first incident whose plan is
// wrong and, once an admin has rejected it, a second one whose plan is right.

export const STAND_IN_PORT = 18080
const ONE_PER = 30 // seconds between two starts of one person: 10 minutes in the real lab
const WRONG = '7a841ce4-554c-4005-997d-79836a383788'
const RIGHT = '1e2e8c1f-bbd5-4e2d-8815-8f7f508eb858'

type Json = Record<string, unknown>
interface Recorded extends Json {
  id: string
  startedAt: string
  timeline: { at: string; step: string; summary: string }[]
  plan: Json
}
interface Incident {
  recorded: Recorded
  alarmAt: number
  approval: 'pending' | 'approved' | 'rejected'
  answeredAt: number | null
}
interface Going {
  scenario: string
  name: string
  startedAt: number
}

const read = (name: string): Json => JSON.parse(readFileSync(join(import.meta.dirname, '../public/recorded', name), 'utf8')) as Json
const recorded = (read('incidents.json').incidents as Recorded[]).filter((i) => i.id === WRONG || i.id === RIGHT)
const scenarios = (read('scenarios.json').scenarios as { id: string; name: string; public: boolean }[]).filter((s) => s.public)
const health = read('health.json')

const now = (): number => Date.now() / 1000
const iso = (seconds: number): string => new Date(seconds * 1000).toISOString()

let going: Going | null = null
let incidents: Incident[] = []
const starts = new Map<string, number>()

// ── The lab: C05's fault stays in until the right plan is approved, any other one is over after 3 seconds ──────────
function run(): Json | null {
  if (going === null) return null
  const inAt = going.startedAt + 1
  const approved = incidents.find((i) => i.approval === 'approved')?.answeredAt ?? null
  const outAt = going.scenario !== 'C05' ? inAt + 3 : approved === null ? Infinity : approved + 2
  const t = now()
  return {
    id: `${going.scenario}-${String(Math.round(going.startedAt))}`,
    scenario: going.scenario,
    name: going.name,
    state: t < inAt ? 'checking' : t < outAt ? 'broken' : t < outAt + 2 ? 'recovering' : 'done',
    started_at: iso(going.startedAt),
    fault_in_at: t < inAt ? null : iso(inAt),
    fault_out_at: t < outAt ? null : iso(outAt),
    repaired: going.scenario === 'C05' && t >= outAt,
    problem: null,
  }
}

const refuse = (status: number, title: string, detail: string): [number, Json] => [status, { type: 'about:blank', title, status, detail }]

function start(user: string | null, scenario: string): [number, Json] {
  if (user === null) return refuse(401, 'Login required', 'This request needs a token')
  const offered = scenarios.find((s) => s.id === scenario)
  if (!offered) return refuse(404, 'No such scenario', `There is no scenario '${scenario}'.`)
  const last = run()
  if (last !== null && last.state !== 'done') return refuse(409, 'Another fault is in', `"${String(last.name)}" is going right now. One fault at a time.`)
  const wait = ONE_PER - (now() - (starts.get(user) ?? -Infinity))
  if (wait > 0) return refuse(429, 'One run every 10 minutes', 'You (or somebody at your address) started one already. Try again in 1 min.')
  starts.set(user, now())
  going = { scenario, name: offered.name, startedAt: now() }
  // Every fault is noticed. The page looks every 5 s: after 9 s it has shown "not told yet"
  incidents = [alarm(WRONG, now() + (scenario === 'C05' ? 9 : 3))]
  return [202, run() ?? {}]
}

// ── The agent: an incident grows step by step after its alarm ──────────────────────────────────────────────────────
function alarm(id: string, at: number): Incident {
  const found = recorded.find((i) => i.id === id)
  if (!found) throw new Error(`the recording has no incident ${id}`)
  return { recorded: found, alarmAt: at, approval: 'pending', answeredAt: null }
}

function shown(incident: Incident): Json {
  const { recorded: all, alarmAt, approval, answeredAt } = incident
  const shift = alarmAt - Date.parse(all.startedAt) / 1000
  const planned = now() > alarmAt + 2
  const recovered = approval === 'approved' && now() > (answeredAt ?? Infinity) + 4
  const until = !planned ? 'triage' : recovered ? 'postmortem' : approval === 'approved' ? 'execute' : approval === 'rejected' ? 'human_approval' : 'plan'
  const end = all.timeline.findIndex((t) => t.step === until)
  return {
    ...all,
    recorded: undefined,
    status: !planned ? 'INVESTIGATING' : recovered ? 'RESOLVED' : 'DIAGNOSED',
    startedAt: iso(alarmAt),
    lastAlertAt: iso(alarmAt),
    resolvedAt: recovered ? iso(now()) : null,
    mttrSeconds: recovered ? now() - alarmAt : null,
    timeline: all.timeline.slice(0, end + 1).map((t) => ({ ...t, at: iso(Date.parse(t.at) / 1000 + shift) })),
    postmortem: recovered ? all.postmortem : null,
    ...(planned ? {} : { rootCause: null, rootCauseSummary: null, hypotheses: [], plan: null }),
  }
}

const alarmed = (): Incident[] => incidents.filter((i) => now() > i.alarmAt)
const find = (id: string): Incident | undefined => alarmed().find((i) => i.recorded.id === id)

function graphql(query: string, variables: Json): Json {
  if (query.includes('serviceHealth')) return { serviceHealth: health.services, serviceLinks: health.links }
  if (query.includes('incident(id')) {
    const found = find(String(variables.id))
    return { incident: found ? shown(found) : null }
  }
  const newestFirst = alarmed().map(shown).reverse()
  return { incidents: { edges: newestFirst.map((node) => ({ node })), pageInfo: { hasNextPage: false } } }
}

function rest(incident: Incident): Json {
  const view = shown(incident)
  return {
    incident_id: incident.recorded.id,
    alerts: [{ occurred_at: view.startedAt }],
    plan: view.plan,
    plan_id: view.plan === null ? null : `plan-${incident.recorded.id.slice(0, 4)}`,
    approval: view.plan === null ? null : incident.approval,
    recovered: view.postmortem === null ? null : true,
  }
}

function answer(user: string | null, id: string, verb: string): [number, Json] {
  if (user !== 'admin') return refuse(user === null ? 401 : 403, 'Not allowed', 'Your token is valid, but your role may not do this')
  const incident = find(id)
  if (!incident) return refuse(404, 'Not found', `no incident ${id}`)
  incident.approval = verb === 'approve' ? 'approved' : 'rejected'
  incident.answeredAt = now()
  if (verb === 'reject') incidents.push(alarm(RIGHT, now() + 2))
  return [200, { approval: incident.approval }]
}

// ── The gateway: who is asking, and the lock on writes that rely on the login cookie (ADR 0022) ────────────────────
function respond(request: IncomingMessage, body: Json): [number, Json] {
  const cookie = /(?:^|; )opspilot_token=([^;]+)/.exec(request.headers.cookie ?? '')?.[1]
  const user = request.headers.authorization?.replace('Bearer ', '') ?? cookie ?? null // the token is simply the name
  const { pathname } = new URL(request.url ?? '/', 'http://stand-in')
  if (pathname === '/graphql') return [200, { data: graphql(String(body.query), (body.variables ?? {}) as Json) }]
  if (pathname === '/auth/token') return [200, { access_token: String(body.username) }]
  if (pathname === '/auth/me') {
    if (user === null) return refuse(401, 'Login required', 'This request needs a token')
    return [200, { subject: `demo:${user}`, roles: [user.toUpperCase()], expiresAt: iso(now() + 1800) }]
  }
  const write = request.method === 'POST'
  if (write && cookie !== undefined && request.headers.authorization === undefined && request.headers['x-xsrf-token'] !== 'stand-in') {
    return refuse(403, 'CSRF token missing', 'A change made with the login cookie needs the X-XSRF-TOKEN header')
  }
  if (pathname === '/api/chaos') return [200, { scenarios: scenarios.map(({ id, name }) => ({ id, name })), run: run() }]
  if (pathname === '/api/chaos/runs' && write) return start(user, String(body.scenario))
  const [, id = '', verb] = /^\/api\/incidents\/([^/]+)(?:\/(approve|reject))?$/.exec(pathname) ?? []
  if (verb !== undefined && write) return answer(user, id, verb)
  const incident = find(id)
  return incident ? [200, rest(incident)] : refuse(404, 'Not found', pathname)
}

function handle(request: IncomingMessage, response: ServerResponse): void {
  let text = ''
  request.on('data', (chunk: Buffer) => { text += chunk.toString() })
  request.on('end', () => {
    const [status, body] = respond(request, text === '' ? {} : (JSON.parse(text) as Json))
    response.writeHead(status, { 'Content-Type': 'application/json', 'Set-Cookie': 'XSRF-TOKEN=stand-in; Path=/' })
    response.end(JSON.stringify(body))
  })
}

// Playwright's global setup: starts it before the tests, and what it returns stops it after them
export default async function setup(): Promise<() => void> {
  const server = createServer(handle)
  await new Promise<void>((resolve) => server.listen(STAND_IN_PORT, '127.0.0.1', resolve))
  return () => { server.close() }
}
