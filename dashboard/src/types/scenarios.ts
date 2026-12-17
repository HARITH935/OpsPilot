import type { Provenance } from './health'

// One chaos scenario as the Chaos Lab shows it: chaos/scenarios/Cxx.yaml plus the graded incident that replays it
// (dashboard/scripts/incidents_from_results.py writes public/recorded/scenarios.json)
export interface Scenario {
  id: string // "C05"
  name: string
  description: string // what is injected, in the scenario's own words
  public: boolean // Part A section 9: only these may be broken by a visitor
  truthService: string
  truthCategory: string
  remediation: string[] // the actions that would fix it (B6)
  incidentId: string | null // the recorded incident to replay; null = the detector raised no alert in the recorded run
  outcome: string | null // how the grader scored the agent: "correct", "wrong", "escalated", "no alert"
}

export interface ScenarioList {
  provenance: Provenance
  scenarios: Scenario[]
}
