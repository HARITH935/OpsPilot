import type { Evidence, IncidentDetail } from '../types/incidents'
import { isObject } from './healthSource'
import { parseDetail } from './incidentDetail'
import type { Source } from './useSource'

// One recorded bad release, from the minute it went out to the minute the shop was healthy again: what the page "Replay"
// tells (Phase 18). It is two incidents. OpsPilot's first answer was wrong and was rejected; the alarm came again, and its
// second answer was right. Every time, number and quote here is read out of the recording: if it lacks one, this throws
// and the page says so, instead of telling a story that didn't happen.
export const FIRST_TRY = '7a841ce4-554c-4005-997d-79836a383788'
export const SECOND_TRY = '1e2e8c1f-bbd5-4e2d-8815-8f7f508eb858'

export interface Fact {
  text: string // in plain words
  original: string // as OpsPilot's tool wrote it down
  used: boolean // its answer rests on it; otherwise it was seen and not used
}

// One time OpsPilot looked for the cause, and what became of its answer
export interface Try {
  incidentId: string
  alarmAt: string
  facts: Fact[]
  answerAt: string
  cause: string
  words: string // the agent's own
  sure: number // 0..1
  plan: string
  decisionAt: string
  decision: 'approved' | 'rejected'
}

export interface Story {
  releasedAt: string // the bad version is out
  first: Try
  second: Try
  backAt: string // the old version is back
  healthyAt: string // and has been for some minutes, which OpsPilot waits for before it says so
  healthyMinutes: number
  runUrl: string // the CI run all this comes from
}

// The recording's names for causes and plans, said to a person. Others would need words of their own
const CAUSES: Record<string, string> = { code_bug: 'a bug in the code', faulty_release: 'a bad release' }
const PLANS: Record<string, string> = { CODE_FIX_PR: 'write a fix for the code', ROLLBACK_DEPLOYMENT: 'go back to the old version' }

function needed<T>(value: T | null | undefined, what: string): T {
  if (value === null || value === undefined) throw new Error(`the recording has no ${what}`)
  return value
}

const RELEASE = /^order-service: revision (\d+), .*newest revision \1 from (\S+Z)/
export const clock = (iso: string): string => new Date(iso).toISOString().slice(11, 19) // 10:49:08, in UTC

// What each kind of evidence says, for whoever has never read a log
const FACTS: ((summary: string) => string | null)[] = [
  (summary) => {
    const [, allowed, share] = /^share of 5xx answers \(SLO < (\d+) %\): order-service ([\d.]+) %/.exec(summary) ?? []
    return share === undefined || allowed === undefined ? null : `${share} % of the order service's answers are errors. Less than ${allowed} % is allowed.`
  },
  (summary) => {
    const [, count, isNew] = /^order-service: .* in the last 5 min \(\d+ lines\): ×(\d+) \S+ (\(new\))?/.exec(summary) ?? []
    return count === undefined ? null : `The order service wrote ${count} errors into its log in 5 minutes${isNew === undefined ? '' : ', of a kind that was not there in the 15 minutes before'}.`
  },
  (summary) => (/^api-gateway: .*Circuit breaker orders: CLOSED → OPEN/.test(summary) ? "The shop's front door stops passing orders on for a while, because too many of them fail." : null),
  (summary) => {
    const releasedAt = RELEASE.exec(summary)?.[2]
    return releasedAt === undefined ? null : `A new version of the order service went out at ${clock(releasedAt)}.`
  },
]

function factsOf(evidence: Evidence[], cited: string[], until: number): Fact[] {
  const seen = evidence.filter((each) => Date.parse(each.timestamp) <= until)
  return FACTS.flatMap((inWords) => {
    const fitting = seen.filter(({ summary }) => inWords(summary) !== null)
    const found = fitting.find(({ dataRef }) => cited.includes(dataRef)) ?? fitting.at(-1)
    return found === undefined ? [] : [{ text: inWords(found.summary) ?? '', original: found.summary, used: cited.includes(found.dataRef) }]
  })
}

// "root cause: order-service, code_bug (0.85): An unhandled … [alert:b435e27d, metrics:a2bb01e4]"
const CONCLUSION = /^root cause: \S+, (\w+) \(([\d.]+)\): (.+) \[(.+)\]$/

function tryOf(incident: IncidentDetail): Try {
  const answered = needed(incident.timeline.find(({ step }) => step === 'human_approval'), 'answer to the plan')
  // The agent may have looked more than once. What counts is the answer the person had before them
  const conclusion = needed(incident.timeline.filter(({ step, at }) => step === 'conclude' && at < answered.at).at(-1), 'root cause')
  const [, cause = '', sure = '', words = '', refs = ''] = needed(CONCLUSION.exec(conclusion.summary), 'root cause that can be read')
  const { action } = needed(incident.plan, 'plan')
  const decision = incident.approval === 'approved' || incident.approval === 'rejected' ? incident.approval : null
  return {
    incidentId: incident.id,
    alarmAt: incident.startedAt,
    facts: factsOf(incident.evidence, refs.split(', '), Date.parse(conclusion.at)),
    answerAt: conclusion.at,
    cause: needed(CAUSES[cause], `words for the cause "${cause}"`),
    words,
    sure: Number(sure),
    plan: needed(PLANS[action], `words for the plan "${action}"`),
    decisionAt: answered.at,
    decision: needed(decision, 'decision'),
  }
}

export function storyOf(incidents: IncidentDetail[]): Story {
  const incident = (id: string): IncidentDetail => needed(incidents.find((each) => each.id === id), `incident ${id}`)
  const [first, second] = [incident(FIRST_TRY), incident(SECOND_TRY)]
  const releases = first.evidence.map(({ summary }) => RELEASE.exec(summary)?.[2])
  const step = (name: string) => needed(second.timeline.find((each) => each.step === name), `step "${name}"`)
  const healthy = step('verify_recovery')
  return {
    releasedAt: needed(releases.find((at) => at !== undefined), 'release'),
    first: tryOf(first),
    second: tryOf(second),
    backAt: step('execute').at,
    healthyAt: healthy.at,
    healthyMinutes: Number(needed(/^recovered: healthy for (\d+) min/.exec(healthy.summary)?.[1], 'recovery')),
    runUrl: needed(second.recorded?.run, 'CI run').url,
  }
}

export function recordedStory(url: string, fetchFn: typeof fetch = fetch): Source<Story> {
  return {
    async load() {
      const response = await fetchFn(url)
      if (!response.ok) throw new Error(`${url} answered ${String(response.status)}`)
      const data: unknown = await response.json()
      if (!isObject(data) || !Array.isArray(data.incidents)) throw new Error('the recording has no incidents')
      return storyOf(data.incidents.filter((each) => isObject(each) && (each.id === FIRST_TRY || each.id === SECOND_TRY)).map(parseDetail))
    },
  }
}
