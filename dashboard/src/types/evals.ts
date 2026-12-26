import type { Provenance } from './health'

// The Evals page's recording (dashboard/scripts/evals_from_results.py writes public/recorded/evals.json from the graded
// chaos runs committed under ml/anomaly-detector/results and agent/results). Every number is the grader's own.

// Where a set of numbers comes from: one CI run, always linked (ADR 0016)
export interface RunRef {
  label: string // "Run 1", "Sample 2"
  date: string // "2026-12-16"
  url: string
  commit: string | null
  note: string | null // what to know before comparing it with the others ("C04-C06 never ran")
}

export interface DetectorSample {
  run: RunRef
  graded: number
  model: { detected: number; medianSeconds: number | null; rightService: number; noisyBefore: number }
  rules: { detected: number; medianSeconds: number | null } // the three SLO alert rules, the baseline the model is compared with
}

export interface AgentRun {
  run: RunRef
  graded: number
  correct: number
  target: number
  alerted: number
  diagnosed: number
  escalated: number
  escalatedGuessRight: number
  rightService: number
  medianSecondsToConclusion: number | null
  incidents: number
  falseAlarmIncidents: number
  tokens: number
  modelCalls: number
  citations: number
  citationsFound: number
}

export interface DetectorCell {
  detected: boolean
  seconds: number | null
  rulesDetected: boolean
}

export interface AgentCell {
  outcome: string // "correct", "wrong", "escalated", "no alert", "not run"
  service: string | null
  category: string | null
  secondsToConclusion: number | null
}

export interface ScenarioRow {
  id: string
  name: string
  truthService: string
  truthCategory: string
  detector: DetectorCell[] // one per detector sample, oldest first
  agent: AgentCell[] // one per agent run, oldest first
}

export interface EvalsReport {
  provenance: Provenance
  targets: { detected: number; correct: number; of: number }
  detector: DetectorSample[]
  agent: AgentRun[]
  scenarios: ScenarioRow[]
}
