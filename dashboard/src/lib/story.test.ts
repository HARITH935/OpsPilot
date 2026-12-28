import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import type { IncidentDetail } from '../types/incidents'
import { parseDetail } from './incidentDetail'
import { clock, FIRST_TRY, SECOND_TRY, storyOf } from './story'

const file = JSON.parse(readFileSync(join(__dirname, '../../public/recorded/incidents.json'), 'utf8')) as { incidents: unknown[] }
const incidents = file.incidents.map(parseDetail)
const story = storyOf(incidents)
const changed = (id: string, change: (incident: IncidentDetail) => IncidentDetail) => () => storyOf(incidents.map((each) => (each.id === id ? change(each) : each)))

describe('the recorded bad release', () => {
  it('has the times it really had', () => {
    const { first, second } = story
    const times = [story.releasedAt, first.alarmAt, first.answerAt, first.decisionAt, second.alarmAt, second.answerAt, second.decisionAt, story.backAt, story.healthyAt]
    expect(times.map(clock)).toEqual(['10:49:08', '10:50:17', '10:50:56', '10:51:08', '10:55:32', '10:55:52', '10:56:08', '10:56:16', '11:01:16'])
    expect([...times].sort()).toEqual(times)
  })

  it('has a wrong answer that was rejected, then a right one that was approved', () => {
    expect(story.first).toMatchObject({ cause: 'a bug in the code', plan: 'write a fix for the code', decision: 'rejected', sure: 0.85 })
    expect(story.second).toMatchObject({ cause: 'a bad release', plan: 'go back to the old version', decision: 'approved', sure: 0.85 })
    expect(story.healthyMinutes).toBe(3)
  })

  // Why the first answer went wrong, as far as the recording can say: it had seen the new version, and left it out
  it('says which evidence each answer rests on', () => {
    const release = 'A new version of the order service went out at 10:49:08.'
    expect(story.first.facts.map(({ used }) => used)).toEqual([true, true, false, false])
    expect(story.first.facts.at(-1)).toMatchObject({ text: release, used: false })
    expect(story.second.facts.map(({ used }) => used)).toEqual([true, true, true, true])
    expect(story.second.facts.at(-1)).toMatchObject({ text: release, used: true })
  })

  it('leaves out what OpsPilot found only after its answer', () => {
    const breaker = story.first.facts[2]?.original
    const again = changed(FIRST_TRY, (each) => ({
      ...each,
      evidence: [...each.evidence, ...each.evidence.filter(({ summary }) => summary === breaker).map((seen) => ({ ...seen, timestamp: story.healthyAt, summary: `${seen.summary}, later` }))],
    }))
    expect(again().first.facts).toEqual(story.first.facts)
  })

  it('has its numbers from the recorded lines', () => {
    for (const { facts, incidentId } of [story.first, story.second]) {
      const { evidence } = incidents.find(({ id }) => id === incidentId) as IncidentDetail
      for (const { text, original } of facts) {
        expect(evidence.map(({ summary }) => summary)).toContain(original)
        for (const number of text.match(/\d+(\.\d+)?(?= %| errors| minutes before)/g) ?? []) expect(original).toContain(number)
      }
    }
    expect(story.first.facts[0]?.text).toBe("6.8 % of the order service's answers are errors. Less than 1 % is allowed.")
    expect(story.second.facts[1]?.text).toBe('The order service wrote 82 errors into its log in 5 minutes.')
  })
})

describe('a recording that lacks something is refused, not filled in', () => {
  it.each([
    ['the second incident', () => storyOf(incidents.filter(({ id }) => id !== SECOND_TRY)), 'no incident 1e2e8c1f'],
    ['the release', changed(FIRST_TRY, (each) => ({ ...each, evidence: [] })), 'no release'],
    ['the answer to the plan', changed(FIRST_TRY, (each) => ({ ...each, timeline: each.timeline.filter(({ step }) => step !== 'human_approval') })), 'no answer to the plan'],
    ['the decision', changed(FIRST_TRY, (each) => ({ ...each, approval: null })), 'no decision'],
    ['a plan it has words for', changed(SECOND_TRY, (each) => ({ ...each, plan: each.plan && { ...each.plan, action: 'SCALE_DEPLOYMENT' } })), 'no words for the plan "SCALE_DEPLOYMENT"'],
    ['the recovery', changed(SECOND_TRY, (each) => ({ ...each, timeline: each.timeline.filter(({ step }) => step !== 'verify_recovery') })), 'no step "verify_recovery"'],
  ])('%s', (_, tell, message) => {
    expect(tell).toThrow(message)
  })
})
