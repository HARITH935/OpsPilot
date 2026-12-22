import type { IncidentList, IncidentStatus, IncidentSummary, RecordedRun, RecordedTruth, Severity } from '../types/incidents'
import { isObject, parseProvenance, postGraphql } from './healthSource'

// Where the Incidents list gets its rows: the agent's GraphQL through the gateway (live) or a recording (the Pages
// build, ADR 0016). Same shape as the Overview's HealthSource, so the page doesn't care which one it has.
export interface IncidentSource {
  load(): Promise<IncidentList>
  refreshMs?: number
}

const STATUSES: readonly IncidentStatus[] = ['open', 'investigating', 'diagnosed', 'escalated', 'resolved']
const SEVERITIES: readonly Severity[] = ['SEV1', 'SEV2', 'SEV3']

const stringOrNull = (v: unknown): string | null => (typeof v === 'string' ? v : null)

// GraphQL names enum values in UPPER_CASE (INVESTIGATING); the agent's own values, which the recording keeps, are lower
// case. Accept both so one parser serves both sources.
export function parseStatus(value: unknown): IncidentStatus {
  const status = typeof value === 'string' ? STATUSES.find((s) => s === value.toLowerCase()) : undefined
  if (!status) throw new Error(`incident: unknown status ${JSON.stringify(value)}`)
  return status
}

function parseSeverity(value: unknown): Severity | null {
  if (value === null || value === undefined) return null // triage has not run yet
  const severity = SEVERITIES.find((s) => s === value)
  if (!severity) throw new Error(`incident: unknown severity ${JSON.stringify(value)}`)
  return severity
}

function parseRun(value: unknown): RecordedRun | null {
  if (!isObject(value)) return null
  const { kind, name, url, commit } = value
  if ((kind !== 'graded' && kind !== 'remediation') || typeof name !== 'string' || typeof url !== 'string' || typeof commit !== 'string') {
    throw new Error('incident: a recorded run needs kind (graded / remediation), name, url and commit')
  }
  return { kind, name, url, commit }
}

function parseTruth(value: unknown): RecordedTruth | undefined {
  if (!isObject(value)) return undefined
  if (typeof value.cluster !== 'string') throw new Error('incident: a recorded truth needs its cluster')
  return {
    cluster: value.cluster,
    scenario: stringOrNull(value.scenario),
    scenarioName: stringOrNull(value.scenarioName),
    truthService: stringOrNull(value.truthService),
    truthCategory: stringOrNull(value.truthCategory),
    agentService: stringOrNull(value.agentService),
    agentCategory: stringOrNull(value.agentCategory),
    graded: value.graded === true,
    outcome: stringOrNull(value.outcome),
    run: parseRun(value.run),
  }
}

// Checks one row instead of trusting it (the type vanishes at runtime) and says which row and what is wrong.
export function parseSummary(data: unknown): IncidentSummary {
  if (!isObject(data) || typeof data.id !== 'string' || data.id === '') throw new Error('incident: no id')
  const { id } = data
  if (typeof data.service !== 'string' || typeof data.startedAt !== 'string') {
    throw new Error(`incident ${id}: needs service and startedAt`)
  }
  if (Number.isNaN(Date.parse(data.startedAt))) throw new Error(`incident ${id}: startedAt is not a time`)
  if (!Array.isArray(data.services) || !data.services.every((s): s is string => typeof s === 'string')) {
    throw new Error(`incident ${id}: services must be a list of names`)
  }
  const mttr = data.mttrSeconds ?? null
  if (mttr !== null && (typeof mttr !== 'number' || !Number.isFinite(mttr))) throw new Error(`incident ${id}: mttrSeconds is not a number`)
  return {
    id,
    severity: parseSeverity(data.severity),
    status: parseStatus(data.status),
    service: data.service,
    services: data.services,
    startedAt: data.startedAt,
    resolvedAt: stringOrNull(data.resolvedAt),
    mttrSeconds: mttr,
    rootCauseSummary: stringOrNull(data.rootCauseSummary),
    recorded: parseTruth(data.recorded),
  }
}

// The recording: { provenance, incidents: [...] } (dashboard/scripts/incidents_from_results.py writes it)
export function parseIncidentList(data: unknown): IncidentList {
  if (!isObject(data)) throw new Error('incident list: not an object')
  const provenance = parseProvenance(data.provenance, 'incident list')
  if (!Array.isArray(data.incidents)) throw new Error('incident list: incidents must be a list')
  return { provenance, incidents: data.incidents.map(parseSummary), hasMore: false }
}

// The list needs no evidence or timeline: a page of 50 stays a few KB. MAX_PAGE on the agent is 50.
const PAGE = 50
const LIST_QUERY = `query Incidents($first: Int!) { incidents(first: $first) {
  edges { node { id severity status service services startedAt resolvedAt mttrSeconds rootCauseSummary } }
  pageInfo { hasNextPage }
} }`
const LIVE_NOTE = 'Read just now from the agent through the gateway (GraphQL incidents), newest first.'
export const INCIDENTS_REFRESH_MS = 10_000 // a new alarm should show up quickly; the agent's cache (12.3) absorbs the repeats

export function graphqlIncidents(url: string, fetchFn: typeof fetch = fetch, now: () => Date = () => new Date()): IncidentSource {
  return {
    refreshMs: INCIDENTS_REFRESH_MS,
    async load() {
      const data = await postGraphql(url, LIST_QUERY, { first: PAGE }, fetchFn)
      const connection = data.incidents
      if (!isObject(connection) || !Array.isArray(connection.edges) || !isObject(connection.pageInfo)) {
        throw new Error('incident list: the answer has no incidents connection')
      }
      const incidents = connection.edges.map((edge: unknown) => {
        if (!isObject(edge)) throw new Error('incident list: an edge is not an object')
        return parseSummary(edge.node)
      })
      return {
        provenance: { kind: 'live', capturedAt: now().toISOString(), note: LIVE_NOTE },
        incidents,
        hasMore: connection.pageInfo.hasNextPage === true,
      }
    },
  }
}

export function recordedIncidents(url: string, fetchFn: typeof fetch = fetch): IncidentSource {
  return {
    async load() {
      const response = await fetchFn(url)
      if (!response.ok) throw new Error(`${url} answered ${String(response.status)}`)
      return parseIncidentList(await response.json())
    },
  }
}

// Live when it can be, the recording when it can't, labelled and saying why (ADR 0016)
export function incidentsWithFallback(primary: IncidentSource, fallback: IncidentSource): IncidentSource {
  return {
    refreshMs: primary.refreshMs,
    async load() {
      try {
        return await primary.load()
      } catch (error) {
        const list = await fallback.load()
        const why = error instanceof Error ? error.message : String(error)
        return { ...list, provenance: { ...list.provenance, note: `Live incidents unavailable (${why}). ${list.provenance.note}` } }
      }
    },
  }
}

// ── What the list shows ────────────────────────────────────────────────────────────────────────────────────────────

export const STATUS_WORDS: Record<IncidentStatus, string> = {
  open: 'Open',
  investigating: 'Investigating',
  diagnosed: 'Diagnosed',
  escalated: 'Escalated to a human',
  resolved: 'Resolved',
}

// "4 min", "2 h 5 min": MTTR is seconds in the API. null = not resolved yet (a dash would hide why, so say so)
export function formatDuration(seconds: number | null): string {
  if (seconds === null) return 'not resolved'
  if (seconds < 60) return `${String(Math.round(seconds))} s`
  const minutes = Math.round(seconds / 60)
  if (minutes < 60) return `${String(minutes)} min`
  const rest = minutes % 60
  return rest === 0 ? `${String(Math.floor(minutes / 60))} h` : `${String(Math.floor(minutes / 60))} h ${String(rest)} min`
}

export function formatTime(iso: string): string {
  return new Date(iso).toISOString().replace('T', ' ').slice(0, 16) + ' UTC'
}
