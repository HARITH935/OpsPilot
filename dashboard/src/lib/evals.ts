import type { AgentCell, AgentRun, DetectorCell, DetectorSample, EvalsReport, RunRef, ScenarioRow } from '../types/evals'
import { isObject, parseProvenance } from './healthSource'
import type { Source } from './useSource'

const str = (v: unknown, what: string): string => {
  if (typeof v !== 'string') throw new Error(`evals: ${what} must be a string`)
  return v
}
const num = (v: unknown, what: string): number => {
  if (typeof v !== 'number' || !Number.isFinite(v)) throw new Error(`evals: ${what} must be a number`)
  return v
}
const numOrNull = (v: unknown, what: string): number | null => (v === null || v === undefined ? null : num(v, what))
const obj = (v: unknown, what: string): Record<string, unknown> => {
  if (!isObject(v)) throw new Error(`evals: ${what} must be an object`)
  return v
}
const list = (v: unknown, what: string): unknown[] => {
  if (!Array.isArray(v)) throw new Error(`evals: ${what} must be a list`)
  return v as unknown[]
}

// Every set of numbers names its run and links it (ADR 0016): a run without a link is refused
function parseRun(data: unknown): RunRef {
  const run = obj(data, 'run')
  const url = str(run.url, 'run.url')
  if (!url.startsWith('https://')) throw new Error('evals: a run must link to its CI run (ADR 0016)')
  return { label: str(run.label, 'run.label'), date: str(run.date, 'run.date'), url, commit: typeof run.commit === 'string' ? run.commit : null, note: typeof run.note === 'string' ? run.note : null }
}

function parseDetector(data: unknown): DetectorSample {
  const d = obj(data, 'detector sample')
  const model = obj(d.model, 'detector model')
  const rules = obj(d.rules, 'detector rules')
  return {
    run: parseRun(d.run),
    graded: num(d.graded, 'graded'),
    model: {
      detected: num(model.detected, 'model.detected'),
      medianSeconds: numOrNull(model.medianSeconds, 'model.medianSeconds'),
      rightService: num(model.rightService, 'model.rightService'),
      noisyBefore: num(model.noisyBefore, 'model.noisyBefore'),
    },
    rules: { detected: num(rules.detected, 'rules.detected'), medianSeconds: numOrNull(rules.medianSeconds, 'rules.medianSeconds') },
  }
}

function parseAgent(data: unknown): AgentRun {
  const a = obj(data, 'agent run')
  return {
    run: parseRun(a.run),
    graded: num(a.graded, 'graded'),
    correct: num(a.correct, 'correct'),
    target: num(a.target, 'target'),
    alerted: num(a.alerted, 'alerted'),
    diagnosed: num(a.diagnosed, 'diagnosed'),
    escalated: num(a.escalated, 'escalated'),
    escalatedGuessRight: num(a.escalatedGuessRight, 'escalatedGuessRight'),
    rightService: num(a.rightService, 'rightService'),
    medianSecondsToConclusion: numOrNull(a.medianSecondsToConclusion, 'medianSecondsToConclusion'),
    incidents: num(a.incidents, 'incidents'),
    falseAlarmIncidents: num(a.falseAlarmIncidents, 'falseAlarmIncidents'),
    tokens: num(a.tokens, 'tokens'),
    modelCalls: num(a.modelCalls, 'modelCalls'),
    citations: num(a.citations, 'citations'),
    citationsFound: num(a.citationsFound, 'citationsFound'),
  }
}

function parseDetectorCell(data: unknown): DetectorCell {
  const c = obj(data, 'detector cell')
  if (typeof c.detected !== 'boolean' || typeof c.rulesDetected !== 'boolean') throw new Error('evals: a detector cell needs detected and rulesDetected')
  return { detected: c.detected, seconds: numOrNull(c.seconds, 'cell.seconds'), rulesDetected: c.rulesDetected }
}

function parseAgentCell(data: unknown): AgentCell {
  const c = obj(data, 'agent cell')
  return {
    outcome: str(c.outcome, 'cell.outcome'),
    service: typeof c.service === 'string' ? c.service : null,
    category: typeof c.category === 'string' ? c.category : null,
    secondsToConclusion: numOrNull(c.secondsToConclusion, 'cell.secondsToConclusion'),
  }
}

export function parseEvals(data: unknown): EvalsReport {
  const root = obj(data, 'report')
  const targets = obj(root.targets, 'targets')
  const detector = list(root.detector, 'detector').map(parseDetector)
  const agent = list(root.agent, 'agent').map(parseAgent)
  const scenarios = list(root.scenarios, 'scenarios').map((s): ScenarioRow => {
    const row = obj(s, 'scenario')
    const id = str(row.id, 'scenario.id')
    const cells = { detector: list(row.detector, `${id}.detector`).map(parseDetectorCell), agent: list(row.agent, `${id}.agent`).map(parseAgentCell) }
    // A column per sample/run: a row with a different count would put its cells under the wrong heading
    if (cells.detector.length !== detector.length || cells.agent.length !== agent.length) {
      throw new Error(`evals: scenario ${id} has a different number of results than there are runs`)
    }
    return { id, name: str(row.name, `${id}.name`), truthService: str(row.truthService, `${id}.truthService`), truthCategory: str(row.truthCategory, `${id}.truthCategory`), ...cells }
  })
  return {
    provenance: parseProvenance(root.provenance, 'evals'),
    targets: { detected: num(targets.detected, 'targets.detected'), correct: num(targets.correct, 'targets.correct'), of: num(targets.of, 'targets.of') },
    detector,
    agent,
    scenarios,
  }
}

// The Evals page reads the recording only: there is no live benchmark until Phase 13's harness exists
export function recordedEvals(url: string, fetchFn: typeof fetch = fetch): Source<EvalsReport> {
  return {
    async load() {
      const response = await fetchFn(url)
      if (!response.ok) throw new Error(`${url} answered ${String(response.status)}`)
      return parseEvals(await response.json())
    },
  }
}

// Seconds to a tenth, as the READMEs of the graded runs quote them ("64.1 s"), so a reader can check them; from 2 minutes
// on the minutes follow in brackets. The graders' medians carry float noise (68.69999…), hence the rounding.
export function formatSeconds(seconds: number | null): string {
  if (seconds === null) return 'n/a'
  const text = `${String(Math.round(seconds * 10) / 10)} s`
  if (seconds < 120) return text
  const whole = Math.round(seconds)
  return `${text} (${String(Math.floor(whole / 60))} min ${String(whole % 60)} s)`
}

export const meetsTarget = (value: number, target: number): boolean => value >= target

// "11 of 12", and whether it reaches the target: the words say it, so colour is never the only signal
export function targetVerdict(value: number, target: number): string {
  return meetsTarget(value, target) ? `target ≥ ${String(target)}: met` : `target ≥ ${String(target)}: missed`
}

// The agent's answer in one cell: what it named, or why there is none
export function answerText(cell: AgentCell): string {
  if (cell.outcome === 'no alert') return 'no alert, nothing to investigate'
  if (cell.outcome === 'not run') return 'the scenario never ran'
  if (cell.service === null) return 'no root cause (escalated)'
  return `${cell.service} / ${cell.category ?? '?'}`
}
