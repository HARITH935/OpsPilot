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
    expect(report.detector).toHaveLength(3)
    expect(report.agent).toHaveLength(2)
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
    expect((await recordedEvals('e.json', fetchFn).load()).agent).toHaveLength(2)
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
  it('says there was nothing to investigate when no alert came', () => {
    expect(answerText({ outcome: 'no alert', service: null, category: null, secondsToConclusion: null })).toBe('no alert, nothing to investigate')
  })
})

// The recording against the committed grades it was made from: a script that read a field wrongly would show up here
describe('the committed recording agrees with the graded results it came from', () => {
  const report = parseEvals(real)
  const agentFolders = ['agent/results/chaos-2026-12-16', 'agent/results/chaos-2026-12-17']
  const detectorFolders = ['ml/anomaly-detector/results/model-v1-chaos-2026-12-14', 'agent/results/chaos-2026-12-16', 'agent/results/chaos-2026-12-17']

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

  it('links every run to its own CI run, never the same one twice', () => {
    const urls = [...report.detector, ...report.agent].map((r) => r.run.url)
    expect(new Set(urls).size).toBe(3) // 3 distinct runs: the detector was graded in both agent runs too
    expect(urls.every((u) => /^https:\/\/github\.com\/.+\/actions\/runs\/\d+$/.test(u))).toBe(true)
  })

  it('keeps the targets of the phases: detector 10 of 12, agent 8 of 12', () => {
    expect(report.targets).toEqual({ detected: 10, correct: 8, of: 12 })
  })
})
