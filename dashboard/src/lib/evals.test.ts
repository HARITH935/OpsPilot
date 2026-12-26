import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it, vi } from 'vitest'
import { answerText, formatSeconds, meetsTarget, parseEvals, recordedEvals, targetVerdict } from './evals'

const dir = join(__dirname, '../..')
const read = (path: string) => JSON.parse(readFileSync(join(dir, path), 'utf8')) as unknown
const real = read('public/recorded/evals.json')
const at = <T>(items: T[], i: number): T => {
  const item = items[i]
  if (item === undefined) throw new Error(`no item ${String(i)}`)
  return item
}

describe('parseEvals', () => {
  const copy = () => structuredClone(real) as Record<string, unknown> & { detector: Record<string, unknown>[]; agent: Record<string, unknown>[]; scenarios: { detector: unknown[] }[] }

  it('reads the committed recording', () => {
    const report = parseEvals(real)
    expect(report.detector).toHaveLength(7)
    expect(report.agent).toHaveLength(6)
    expect(report.scenarios).toHaveLength(12)
  })

  it('refuses a run without a link to the CI run that made it (ADR 0016)', () => {
    const data = copy()
    at(data.agent, 0).run = { label: 'Run 1', date: '2026-12-16', url: '', commit: null }
    expect(() => parseEvals(data)).toThrow('must link to its CI run')
  })

  it('refuses a recording without provenance', () => {
    const data = copy()
    delete data.provenance
    expect(() => parseEvals(data)).toThrow('no provenance')
  })

  it('refuses a scenario with fewer results than there are runs: its cells would sit under the wrong heading', () => {
    const data = copy()
    at(data.scenarios, 0).detector.pop()
    expect(() => parseEvals(data)).toThrow('different number of results')
  })

  it('names the field that is not a number', () => {
    const data = copy()
    at(data.agent, 1).correct = '3'
    expect(() => parseEvals(data)).toThrow('correct must be a number')
  })
})

describe('recordedEvals', () => {
  it('loads and parses the recording', async () => {
    const fetchFn = vi.fn().mockResolvedValue(new Response(JSON.stringify(real)))
    expect((await recordedEvals('e.json', fetchFn).load()).agent).toHaveLength(6)
  })
  it('says what could not be read', async () => {
    await expect(recordedEvals('e.json', vi.fn().mockResolvedValue(new Response('', { status: 404 }))).load()).rejects.toThrow('e.json answered 404')
  })
})

describe('formatSeconds', () => {
  it.each<[number | null, string]>([
    [null, 'n/a'],
    [68.69999999999999, '68.7 s'], // the grader's float noise
    [64.1, '64.1 s'],
    [119.9, '119.9 s'], // still seconds only
    [120, '120 s (2 min 0 s)'],
    [497.5, '497.5 s (8 min 18 s)'], // 497.5 rounds to 498 s
    [361.15, '361.2 s (6 min 1 s)'], // 361.15 prints as 361.2 (a tenth), 361 whole seconds
  ])('%s -> %s', (seconds, text) => {
    expect(formatSeconds(seconds)).toBe(text)
  })
})

describe('targets', () => {
  it('meets a target at the target, not only above it', () => {
    expect(meetsTarget(8, 8)).toBe(true)
    expect(meetsTarget(7, 8)).toBe(false)
  })
  it('says met or missed in words', () => {
    expect(targetVerdict(3, 8)).toBe('target ≥ 8: missed')
    expect(targetVerdict(11, 10)).toBe('target ≥ 10: met')
  })
})

describe('answerText', () => {
  it('names the service and category', () => {
    expect(answerText({ outcome: 'wrong', service: 'redis', category: 'transient', secondsToConclusion: 1 })).toBe('redis / transient')
  })
  it('says an escalation named nothing', () => {
    expect(answerText({ outcome: 'escalated', service: null, category: null, secondsToConclusion: null })).toBe('no root cause (escalated)')
  })
  it('says a scenario never ran', () => {
    expect(answerText({ outcome: 'not run', service: null, category: null, secondsToConclusion: null })).toBe('the scenario never ran')
  })
  it('says there was nothing to investigate when no alert came', () => {
    expect(answerText({ outcome: 'no alert', service: null, category: null, secondsToConclusion: null })).toBe('no alert, nothing to investigate')
  })
})

// The recording against the committed grades it was made from: a script that read a field wrongly would show up here
describe('the committed recording agrees with the graded results it came from', () => {
  const report = parseEvals(real)
  const agentFolders = ['16', '17', '18', '22', '23'].map((day) => `agent/results/chaos-2026-12-${day}`)
  const detectorFolders = ['ml/anomaly-detector/results/model-v1-chaos-2026-12-14', ...agentFolders, 'ml/anomaly-detector/results/model-v2-chaos-2026-12-23']

  it.each(agentFolders.map((folder, i) => [folder, i] as const))('agent %s: the summary and the 12 rows tell the same story', (folder, i) => {
    const summary = (read(`../${folder}/grades/agent-grades.json`) as { summary: Record<string, number> }).summary
    const run = at(report.agent, i)
    expect(run.correct).toBe(summary.correct)
    expect(run.target).toBe(summary.target)
    expect(run.tokens).toBe(summary.tokens)
    expect(report.scenarios.filter((s) => at(s.agent, i).outcome === 'correct')).toHaveLength(run.correct)
    expect(report.scenarios.filter((s) => at(s.agent, i).outcome === 'escalated')).toHaveLength(run.escalated)
  })

  it.each(detectorFolders.map((folder, i) => [folder, i] as const))('detector %s: the table and the 12 rows tell the same story', (folder, i) => {
    const model = (read(`../${folder}/grades/grades.json`) as { model: Record<string, number> }).model
    const sample = at(report.detector, i)
    expect(sample.model.detected).toBe(model.detected)
    expect(report.scenarios.filter((s) => at(s.detector, i).detected)).toHaveLength(sample.model.detected)
    expect(report.scenarios.filter((s) => at(s.detector, i).rulesDetected)).toHaveLength(sample.rules.detected)
  })

  // Run 6 has no common grade file (one of its clusters failed): the script adds up the three that ran
  it('run 6 is the sum of its three clusters, and C04-C06 are "not run"', () => {
    const run = at(report.agent, 5)
    const parts = ['C01-C03', 'C07-C09', 'C10-C12'].map(
      (cluster) => (read(`../agent/results/chaos-2026-12-25/${cluster}/agent-grades/agent-grades.json`) as { summary: Record<string, number> }).summary,
    )
    const sum = (key: string) => parts.reduce((total, part) => total + (part[key] ?? NaN), 0)
    expect([run.graded, run.correct, run.rightService, run.modelCalls, run.citationsFound]).toEqual([9, 4, 7, 102, 127]) // as its README says
    expect(run.tokens).toBe(sum('tokens'))
    expect(run.incidents).toBe(sum('incidents'))
    expect(run.medianSecondsToConclusion).toBeCloseTo(172.65) // the middle of its four right answers: 107.5, 115.8, 229.5, 270.9
    expect(report.scenarios.filter((s) => at(s.agent, 5).outcome === 'correct').map((s) => s.id)).toEqual(['C01', 'C08', 'C10', 'C12'])
    expect(report.scenarios.filter((s) => at(s.agent, 5).outcome === 'not run').map((s) => s.id)).toEqual(['C04', 'C05', 'C06'])
  })

  it('says which runs can not be compared as they are', () => {
    expect(report.agent.map((r) => r.run.note !== null)).toEqual([false, false, false, true, false, true])
    expect(at(report.agent, 3).run.note).toContain('not a valid measure')
    expect(report.detector.map((s) => s.run.note !== null)).toEqual([false, false, false, false, false, false, true]) // the quota is the agent's problem
  })

  it('links every run to its own CI run, never the same one twice', () => {
    const urls = [...report.detector, ...report.agent].map((r) => r.run.url)
    expect(new Set(urls).size).toBe(8) // 13 rows, 8 runs: the detector was graded in five of the agent's runs too
    expect(urls.every((u) => /^https:\/\/github\.com\/.+\/actions\/runs\/\d+$/.test(u))).toBe(true)
  })

  it('keeps the targets of the phases: detector 10 of 12, agent 8 of 12', () => {
    expect(report.targets).toEqual({ detected: 10, correct: 8, of: 12 })
  })
})
