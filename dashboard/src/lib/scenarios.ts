import type { Scenario, ScenarioList } from '../types/scenarios'
import { isObject, parseProvenance } from './healthSource'
import type { Source } from './useSource'

const str = (v: unknown, what: string): string => {
  if (typeof v !== 'string') throw new Error(`scenario: ${what} must be a string`)
  return v
}

function parseScenario(data: unknown): Scenario {
  if (!isObject(data)) throw new Error('scenario: not an object')
  const id = str(data.id, 'id')
  if (id === '') throw new Error('scenario: no id')
  if (typeof data.public !== 'boolean') throw new Error(`scenario ${id}: public must be true or false`)
  if (!Array.isArray(data.remediation) || !data.remediation.every((r): r is string => typeof r === 'string')) {
    throw new Error(`scenario ${id}: remediation must be a list of names`)
  }
  const incidentId = data.incidentId ?? null
  if (incidentId !== null && typeof incidentId !== 'string') throw new Error(`scenario ${id}: incidentId must be a string or null`)
  return {
    id,
    name: str(data.name, 'name'),
    description: str(data.description, 'description'),
    public: data.public,
    truthService: str(data.truthService, 'truthService'),
    truthCategory: str(data.truthCategory, 'truthCategory'),
    remediation: data.remediation,
    incidentId,
    outcome: typeof data.outcome === 'string' ? data.outcome : null,
  }
}

export function parseScenarioList(data: unknown): ScenarioList {
  if (!isObject(data)) throw new Error('scenario list: not an object')
  const provenance = parseProvenance(data.provenance, 'scenario list')
  if (!Array.isArray(data.scenarios)) throw new Error('scenario list: scenarios must be a list')
  return { provenance, scenarios: data.scenarios.map(parseScenario) }
}

// The cards and their replays are always the recording's; what can be broken right now is the live lab's to say (live.ts)
export function recordedScenarios(url: string, fetchFn: typeof fetch = fetch): Source<ScenarioList> {
  return {
    async load() {
      const response = await fetchFn(url)
      if (!response.ok) throw new Error(`${url} answered ${String(response.status)}`)
      return parseScenarioList(await response.json())
    },
  }
}

// Part A section 9: a visitor may only break what is whitelisted with `public: true`. The page never offers the rest.
export const publicScenarios = (list: ScenarioList): Scenario[] => list.scenarios.filter((s) => s.public)

// Seconds since the start as "+m:ss": the timeline of a replay is relative, like a stopwatch
export function offsetLabel(startIso: string, atIso: string): string {
  const seconds = Math.max(0, Math.round((Date.parse(atIso) - Date.parse(startIso)) / 1000))
  return `+${String(Math.floor(seconds / 60))}:${String(seconds % 60).padStart(2, '0')}`
}

// A replay shows one more step each tick until all are shown
export const REPLAY_STEP_MS = 600
export const nextShown = (shown: number, total: number): number => Math.min(total, shown + 1)

// How the replayed run ended, in words that put the agent's answer beside the truth
export function replayOutcome(scenario: Scenario, agentService: string | null, agentCategory: string | null): string {
  const truth = `${scenario.truthService} / ${scenario.truthCategory}`
  if (agentService === null) return `The agent named no root cause and escalated to a human. The real cause was ${truth}.`
  const said = `${agentService} / ${agentCategory ?? '?'}`
  return said === truth ? `The agent named ${said}: right.` : `The agent named ${said}. The real cause was ${truth}.`
}
