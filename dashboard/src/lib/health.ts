import type { CallLink, HealthSnapshot, HealthStatus, ServiceHealth } from '../types/health'

// The SLOs of Part B §B3 (the same limits as the agent's evidence and the Alertmanager rules)
export const SLO_P95_SECONDS = 0.3
export const SLO_ERROR_SHARE = 0.01

// Healthy, failing (beyond an SLO) or unknown (no data). Three states on purpose: a colour must mean one thing.
export function statusOf(service: ServiceHealth): HealthStatus {
  const { errorShare, p95Seconds } = service
  if (errorShare === null && p95Seconds === null) return 'unknown'
  if ((errorShare ?? 0) > SLO_ERROR_SHARE || (p95Seconds ?? 0) > SLO_P95_SECONDS) return 'failing'
  return 'healthy'
}

export interface SloCard {
  id: 'p95' | 'errors' | 'healthy' | 'traffic'
  label: string
  value: string
  target: string
  status: HealthStatus
  detail: string // which service, for the worst-case cards
}

const percent = (share: number): string => `${(share * 100).toFixed(share < 0.001 && share > 0 ? 2 : 1)} %`
const millis = (seconds: number): string => `${Math.round(seconds * 1000).toString()} ms`

// The cards at the top of the Overview. For latency and errors the worst service is shown: one bad service is what
// an operator must see, and an average would hide it.
export function sloCards(snapshot: HealthSnapshot): SloCard[] {
  const { services } = snapshot
  const worst = (pick: (s: ServiceHealth) => number | null): { s: ServiceHealth; v: number } | null => {
    let best: { s: ServiceHealth; v: number } | null = null
    for (const s of services) {
      const v = pick(s)
      if (v !== null && (best === null || v > best.v)) best = { s, v }
    }
    return best
  }
  const p95 = worst((s) => s.p95Seconds)
  const errors = worst((s) => s.errorShare)
  const healthy = services.filter((s) => statusOf(s) === 'healthy').length
  const failing = services.filter((s) => statusOf(s) === 'failing').length
  const rps = services.reduce((sum, s) => sum + (s.requestsPerSecond ?? 0), 0)

  return [
    {
      id: 'p95',
      label: 'Slowest p95 latency',
      value: p95 ? millis(p95.v) : 'no data',
      target: `SLO < ${millis(SLO_P95_SECONDS)}`,
      status: p95 ? (p95.v > SLO_P95_SECONDS ? 'failing' : 'healthy') : 'unknown',
      detail: p95?.s.name ?? '',
    },
    {
      id: 'errors',
      label: 'Highest error share',
      value: errors ? percent(errors.v) : 'no data',
      target: `SLO < ${percent(SLO_ERROR_SHARE)}`,
      status: errors ? (errors.v > SLO_ERROR_SHARE ? 'failing' : 'healthy') : 'unknown',
      detail: errors === null ? '' : errors.v === 0 ? 'none at all' : errors.s.name, // not a name when every service is at 0
    },
    {
      id: 'healthy',
      label: 'Services within SLO',
      value: `${healthy.toString()} of ${services.length.toString()}`,
      target: 'all of them',
      status: failing > 0 ? 'failing' : healthy === 0 ? 'unknown' : 'healthy',
      detail: failing > 0 ? `${failing.toString()} failing` : `${(services.length - healthy).toString()} without data`,
    },
    {
      id: 'traffic',
      label: 'Requests per second',
      value: rps.toFixed(1),
      target: 'all services together',
      status: 'unknown', // traffic has no SLO: no colour
      detail: 'a request through the gateway is counted again in each service behind it',
    },
  ]
}

export interface Placed {
  name: string
  x: number
  y: number
}

const COLUMN = 280
const ROW = 120

// Where each service sits on the map: columns by distance (in calls) from the entry, rows spread inside a column.
// The entry is the api-gateway if present, else the first service that nobody calls, else the first one. The shop's
// real graph has a cycle (the saga's Kafka events go both ways), so a plain top-down tree can't exist: distance
// from the entry is the one rule that always works.
export function layout(names: string[], links: CallLink[], entry?: string): Placed[] {
  const sorted = [...names].sort()
  const called = new Set(links.map((l) => l.callee))
  const start = entry && sorted.includes(entry) ? entry : (sorted.find((n) => !called.has(n)) ?? sorted[0])

  const rank = new Map<string, number>()
  if (start !== undefined) {
    rank.set(start, 0)
    const queue = [start]
    for (let at = queue.shift(); at !== undefined; at = queue.shift()) {
      for (const link of links) {
        if (link.caller === at && sorted.includes(link.callee) && !rank.has(link.callee)) {
          rank.set(link.callee, (rank.get(at) ?? 0) + 1)
          queue.push(link.callee)
        }
      }
    }
  }
  const unreached = Math.max(-1, ...rank.values()) + 1 // services no call reaches: a column of their own at the end

  const columns = new Map<number, string[]>()
  for (const name of sorted) {
    const column = rank.get(name) ?? unreached
    columns.set(column, [...(columns.get(column) ?? []), name])
  }
  const placed: Placed[] = []
  for (const [column, members] of [...columns].sort(([a], [b]) => a - b)) {
    members.forEach((name, i) => {
      placed.push({ name, x: column * COLUMN, y: (i - (members.length - 1) / 2) * ROW })
    })
  }
  return placed
}

export interface MergedLink {
  from: string // the left / upper end as placed on the map
  to: string
  calls: number // both directions added up
  both: boolean // do they call each other? (the saga's events go both ways)
}

// One edge per pair of services. A map with an arrow each way between the same two boxes draws them on top of each
// other and their labels collide; a double arrow with the total says the same. Oriented so that it runs left to
// right (top to bottom inside a column), which is how the map reads.
export function mergeLinks(links: CallLink[], placed: Placed[]): MergedLink[] {
  const at = new Map(placed.map((p) => [p.name, p]))
  const pairs = new Map<string, { from: string; to: string; calls: number; forward: boolean; back: boolean }>()
  for (const link of links) {
    const caller = at.get(link.caller)
    const callee = at.get(link.callee)
    if (!caller || !callee || caller.name === callee.name) continue // a service the map doesn't show, or itself
    const leftToRight = caller.x < callee.x || (caller.x === callee.x && caller.y <= callee.y)
    const [from, to] = leftToRight ? [caller.name, callee.name] : [callee.name, caller.name]
    const key = `${from}->${to}`
    const pair = pairs.get(key) ?? { from, to, calls: 0, forward: false, back: false }
    pair.calls += link.calls
    if (leftToRight) pair.forward = true
    else pair.back = true
    pairs.set(key, pair)
  }
  return [...pairs.values()].map(({ from, to, calls, forward, back }) => ({ from, to, calls, both: forward && back }))
}

// Which side of each box an arrow uses, on a map placed by `layout`. Between columns: right to left. Inside a column:
// top to bottom between neighbours, else `round` the right side, clear of the boxes in between.
export function arrowSides(from: Placed, to: Placed): { source: 'r' | 'b'; target: 'l' | 't' | 'r'; round: boolean } {
  if (from.x !== to.x) return { source: 'r', target: 'l', round: false }
  return Math.abs(from.y - to.y) <= ROW ? { source: 'b', target: 't', round: false } : { source: 'r', target: 'r', round: true }
}
