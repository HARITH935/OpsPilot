import type { Provenance } from './health'

// What the Incidents pages draw (Part B §B5.6 `incidents` / `incident`). Written by hand from the agent's GraphQL
// schema (agent/app/graphql_api.py); the parsers in lib/incidents.ts check the shape at runtime.

export type Severity = 'SEV1' | 'SEV2' | 'SEV3'
// The GraphQL enum names are UPPER_CASE (INVESTIGATING); the dashboard works with the agent's own lowercase values
export type IncidentStatus = 'open' | 'investigating' | 'diagnosed' | 'escalated' | 'resolved'
export type EvidenceSource = 'logs' | 'metrics' | 'traces' | 'changes' | 'k8s' | 'memory'

// One row of the list: no evidence or timeline, so a page of 50 stays small
export interface IncidentSummary {
  id: string
  severity: Severity | null // null until triage has run
  status: IncidentStatus
  service: string // the service that alarmed first
  services: string[] // every service that alarmed
  startedAt: string // ISO time of the first alarm
  resolvedAt: string | null
  mttrSeconds: number | null // null until the incident is resolved (nothing resolves one before Phase 10)
  rootCauseSummary: string | null // null = the agent named no root cause (it escalated)
  // Only a recording knows the truth: which chaos scenario was injected, so a visitor can compare the agent's answer
  // with what really broke. A live incident has no such label.
  recorded?: RecordedTruth
}

export interface RecordedTruth {
  cluster: string // which CI cluster of the graded run it came from
  scenario: string | null // "C05"; null = no scenario was injected (a false alarm)
  scenarioName: string | null
  truthService: string | null
  truthCategory: string | null
  agentService: string | null // what the agent named (null = it escalated without a root cause)
  agentCategory: string | null
  graded: boolean // the grader scored this incident for its scenario (a scenario can raise more than one incident)
  outcome: string | null // the grader's verdict, as it wrote it: "correct", "wrong", "escalated", "no alert"
  run: RecordedRun | null // the CI run it was recorded in (every incident of the committed recording has one)
}

// Which run produced a recorded incident: the graded chaos run (diagnosis only) or the remediation run (a plan, an
// admin's answer, a recovery check, a postmortem)
export interface RecordedRun {
  kind: 'graded' | 'remediation'
  name: string
  url: string
  commit: string
}

// An admin's answer to a plan, or "pending" while it waits
export type Approval = 'pending' | 'approved' | 'rejected'

export interface Evidence {
  source: EvidenceSource
  summary: string
  query: string // the exact query the agent ran
  dataRef: string // the id a hypothesis cites
  timestamp: string
}

export interface Hypothesis {
  id: string
  statement: string
  rootService: string
  category: string
  confidence: number // 0..1
  supporting: string[] // dataRefs of evidence
  contradicting: string[]
}

export interface TimelineEntry {
  at: string
  step: string
  summary: string
}

export interface RemediationPlan {
  action: string
  target: string
  params: Record<string, unknown>
  risk: 'low' | 'medium' | 'high'
  rationale: string
}

export interface IncidentDetail extends IncidentSummary {
  rootCause: Hypothesis | null
  hypotheses: Hypothesis[]
  evidence: Evidence[]
  timeline: TimelineEntry[]
  plan: RemediationPlan | null
  // What came of the plan. A live incident's answer comes from the agent's REST read (lib/decision.ts); these three are
  // what a recording kept: null = none (not planned, or no answer was needed), or not read
  approval: Approval | null
  recovered: boolean | null // the recovery check's verdict on a carried-out plan
  postmortem: string | null // markdown, written once the recovery was judged
  blastRadius: string[]
}

export interface IncidentList {
  provenance: Provenance
  incidents: IncidentSummary[]
  hasMore: boolean // the agent has older incidents than the page shows
}

// One incident for the detail page, and where it came from
export interface IncidentView {
  provenance: Provenance
  incident: IncidentDetail
}
