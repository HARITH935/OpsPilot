import type {
  Approval,
  Evidence,
  EvidenceSource,
  Hypothesis,
  IncidentDetail,
  IncidentView,
  RemediationPlan,
  TimelineEntry,
} from '../types/incidents'
import type { Provenance } from '../types/health'
import { isObject, parseProvenance, postGraphql } from './healthSource'
import { parseSummary } from './incidents'

// Where the detail page gets one incident: the agent's GraphQL (live) or the recording (Pages build, ADR 0016).
export interface IncidentViewSource {
  load(): Promise<IncidentView>
  refreshMs?: number
}

const SOURCES: readonly EvidenceSource[] = ['logs', 'metrics', 'traces', 'changes', 'k8s', 'memory']
const RISKS = ['low', 'medium', 'high'] as const

const strings = (v: unknown, what: string): string[] => {
  if (!Array.isArray(v) || !v.every((x): x is string => typeof x === 'string')) throw new Error(`${what} must be a list of strings`)
  return v
}

export function parseHypothesis(data: unknown): Hypothesis {
  if (!isObject(data) || typeof data.id !== 'string') throw new Error('hypothesis: no id')
  if (typeof data.statement !== 'string' || typeof data.rootService !== 'string' || typeof data.category !== 'string') {
    throw new Error(`hypothesis ${data.id}: needs statement, rootService and category`)
  }
  const { confidence } = data
  if (typeof confidence !== 'number' || !(confidence >= 0 && confidence <= 1)) {
    throw new Error(`hypothesis ${data.id}: confidence must be a number from 0 to 1`)
  }
  return {
    id: data.id,
    statement: data.statement,
    rootService: data.rootService,
    category: data.category,
    confidence,
    supporting: strings(data.supporting, `hypothesis ${data.id}: supporting`),
    contradicting: strings(data.contradicting, `hypothesis ${data.id}: contradicting`),
  }
}

export function parseEvidence(data: unknown): Evidence {
  if (!isObject(data)) throw new Error('evidence: not an object')
  // GraphQL's enum name is upper case (METRICS), the recording's lower case: both work
  const raw = data.source
  const source = typeof raw === 'string' ? SOURCES.find((s) => s === raw.toLowerCase()) : undefined
  if (!source) throw new Error(`evidence: unknown source ${JSON.stringify(data.source)}`)
  if (typeof data.summary !== 'string' || typeof data.query !== 'string' || typeof data.dataRef !== 'string' || typeof data.timestamp !== 'string') {
    throw new Error('evidence: needs summary, query, dataRef and timestamp')
  }
  return { source, summary: data.summary, query: data.query, dataRef: data.dataRef, timestamp: data.timestamp }
}

function parseTimeline(data: unknown): TimelineEntry {
  if (!isObject(data) || typeof data.at !== 'string' || typeof data.step !== 'string' || typeof data.summary !== 'string') {
    throw new Error('timeline: an entry needs at, step and summary')
  }
  return { at: data.at, step: data.step, summary: data.summary }
}

const APPROVALS: readonly Approval[] = ['pending', 'approved', 'rejected']

// null / absent = none (a live read doesn't ask for it: the decision panel reads it from the agent's REST API)
function parseApproval(data: unknown): Approval | null {
  if (data === null || data === undefined) return null
  const approval = APPROVALS.find((a) => a === data)
  if (!approval) throw new Error(`incident: unknown approval ${JSON.stringify(data)}`)
  return approval
}

export function parsePlan(data: unknown): RemediationPlan | null {
  if (data === null || data === undefined) return null
  if (!isObject(data) || typeof data.action !== 'string' || typeof data.target !== 'string' || typeof data.rationale !== 'string') {
    throw new Error('plan: needs action, target and rationale')
  }
  const risk = RISKS.find((r) => r === data.risk)
  if (!risk) throw new Error(`plan: unknown risk ${JSON.stringify(data.risk)}`)
  return { action: data.action, target: data.target, params: isObject(data.params) ? data.params : {}, risk, rationale: data.rationale }
}

const list = <T>(v: unknown, what: string, parse: (x: unknown) => T): T[] => {
  if (!Array.isArray(v)) throw new Error(`${what} must be a list`)
  return v.map(parse)
}

// Checks the whole incident instead of trusting it (the list rows are checked by parseSummary)
export function parseDetail(data: unknown): IncidentDetail {
  const summary = parseSummary(data)
  if (!isObject(data)) throw new Error('incident: not an object') // for the compiler: parseSummary already refused it
  return {
    ...summary,
    rootCause: data.rootCause === null || data.rootCause === undefined ? null : parseHypothesis(data.rootCause),
    hypotheses: list(data.hypotheses, `incident ${summary.id}: hypotheses`, parseHypothesis),
    evidence: list(data.evidence, `incident ${summary.id}: evidence`, parseEvidence),
    timeline: list(data.timeline, `incident ${summary.id}: timeline`, parseTimeline),
    plan: parsePlan(data.plan),
    approval: parseApproval(data.approval),
    recovered: typeof data.recovered === 'boolean' ? data.recovered : null,
    postmortem: typeof data.postmortem === 'string' && data.postmortem !== '' ? data.postmortem : null,
    blastRadius: strings(data.blastRadius, `incident ${summary.id}: blastRadius`),
  }
}

const HYPOTHESIS = 'id statement rootService category confidence supporting contradicting'
const DETAIL_QUERY = `query Incident($id: ID!) { incident(id: $id) {
  id severity status service services startedAt resolvedAt mttrSeconds rootCauseSummary blastRadius
  rootCause { ${HYPOTHESIS} }
  hypotheses { ${HYPOTHESIS} }
  evidence { source summary query dataRef timestamp }
  timeline { at step summary }
  plan { action target params risk rationale }
  postmortem
} }`
const LIVE_NOTE = 'Read just now from the agent through the gateway (GraphQL incident). Reloaded every few seconds while it is investigated.'
export const DETAIL_REFRESH_MS = 5_000 // the agent's cache is told on every step (12.6a), so each ask sees the newest step

export function graphqlIncident(url: string, id: string, fetchFn: typeof fetch = fetch, now: () => Date = () => new Date()): IncidentViewSource {
  return {
    refreshMs: DETAIL_REFRESH_MS,
    async load() {
      const data = await postGraphql(url, DETAIL_QUERY, { id }, fetchFn)
      if (data.incident === null || data.incident === undefined) throw new Error(`the agent has no incident ${id}`)
      return {
        provenance: { kind: 'live', capturedAt: now().toISOString(), note: LIVE_NOTE },
        incident: parseDetail(data.incident),
      }
    },
  }
}

// A recording's banner describes the whole file (its newest incident, the graded run). One incident page should name the
// incident's own run, commit and time: a remediation-run incident must not say it came from the graded run's commit.
export function incidentProvenance(provenance: Provenance, incident: IncidentDetail): Provenance {
  const run = incident.recorded?.run
  if (provenance.kind !== 'recording' || !run) return provenance
  return {
    ...provenance,
    capturedAt: incident.startedAt,
    runUrl: run.url,
    commit: run.commit,
    note: `One incident of the ${run.name}, replayed as the agent recorded it. What really happened is in the box below.`,
  }
}

// The recording is the whole list's file: one download serves the list and every detail page (the browser caches it)
export function recordedIncident(url: string, id: string, fetchFn: typeof fetch = fetch): IncidentViewSource {
  return {
    async load() {
      const response = await fetchFn(url)
      if (!response.ok) throw new Error(`${url} answered ${String(response.status)}`)
      const data: unknown = await response.json()
      if (!isObject(data)) throw new Error('incident list: not an object')
      const provenance = parseProvenance(data.provenance, 'incident list')
      if (!Array.isArray(data.incidents)) throw new Error('incident list: incidents must be a list')
      const found: unknown = data.incidents.find((i: unknown) => isObject(i) && i.id === id)
      if (found === undefined) throw new Error(`the recording has no incident ${id}`)
      return { provenance, incident: parseDetail(found) }
    },
  }
}

// Live when it can be, the recording when it can't, labelled and saying why (ADR 0016). If neither has the incident,
// both reasons are given.
export function incidentWithFallback(primary: IncidentViewSource, fallback: IncidentViewSource): IncidentViewSource {
  const words = (e: unknown) => (e instanceof Error ? e.message : String(e))
  return {
    refreshMs: primary.refreshMs,
    async load() {
      try {
        return await primary.load()
      } catch (liveError) {
        try {
          const view = await fallback.load()
          return { ...view, provenance: { ...view.provenance, note: `Live incident unavailable (${words(liveError)}). ${view.provenance.note}` } }
        } catch (recordingError) {
          throw new Error(`${words(liveError)}; ${words(recordingError)}`, { cause: recordingError })
        }
      }
    },
  }
}

// ── What the page shows ────────────────────────────────────────────────────────────────────────────────────────────

export const SOURCE_ORDER: readonly EvidenceSource[] = SOURCES

export const SOURCE_WORDS: Record<EvidenceSource, string> = {
  logs: 'Logs',
  metrics: 'Metrics',
  traces: 'Traces',
  changes: 'Code changes',
  k8s: 'Kubernetes',
  memory: 'Memory',
}

export const confidencePercent = (confidence: number): string => `${String(Math.round(confidence * 100))} %`

// A hypothesis cites evidence by dataRef ("metrics:623305d1"). `evidence` null = the citation points at nothing the
// page has: say so rather than hide it (the verifier is meant to forbid it, and the page should show if it ever fails).
export function resolveCitations(refs: string[], evidence: Evidence[]): { ref: string; evidence: Evidence | null }[] {
  const byRef = new Map(evidence.map((e) => [e.dataRef, e]))
  return refs.map((ref) => ({ ref, evidence: byRef.get(ref) ?? null }))
}

// Evidence grouped by where it came from, in a fixed order; sources without any are left out
export function groupBySource(evidence: Evidence[]): { source: EvidenceSource; items: Evidence[] }[] {
  return SOURCES.map((source) => ({ source, items: evidence.filter((e) => e.source === source) })).filter((g) => g.items.length > 0)
}

// The other hypotheses, strongest first: what the agent considered and did not choose
export function alternatives(incident: IncidentDetail): Hypothesis[] {
  return incident.hypotheses.filter((h) => h.id !== incident.rootCause?.id).sort((a, b) => b.confidence - a.confidence)
}

// "triage" -> "Triage", "dependency_analysis" -> "Dependency analysis"
export function stepLabel(step: string): string {
  const words = step.replace(/_/g, ' ')
  return words.charAt(0).toUpperCase() + words.slice(1)
}
