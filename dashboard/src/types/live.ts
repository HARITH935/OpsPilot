// What the Chaos API answers (chaos/opspilot_chaos/api.py; step 12.7, ADR 0040). It never says who started a run.

// checking: is the shop calm? · broken: the fault is in · recovering: it is out again · done / failed: over
export type RunState = 'checking' | 'broken' | 'recovering' | 'done' | 'failed'

export interface LiveRun {
  id: string
  scenario: string // "C05"
  name: string
  state: RunState
  startedAt: string
  faultInAt: string | null
  faultOutAt: string | null
  repaired: boolean // somebody's approved rollback took the fault out, before the lab did
  problem: string | null // in words, when the run did not go as planned
}

export interface Lab {
  scenarios: { id: string; name: string }[] // what a visitor may start
  run: LiveRun | null // the one going, or the last one
}
