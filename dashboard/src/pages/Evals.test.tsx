import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { parseEvals } from '../lib/evals'
import { EvalsView } from './Evals'

const real = parseEvals(JSON.parse(readFileSync(join(__dirname, '../../public/recorded/evals.json'), 'utf8')))
const html = renderToStaticMarkup(<EvalsView report={real} />)

describe('EvalsView', () => {
  it('says in words that the agent missed its target and the detector met its own', () => {
    expect(html).toContain('target ≥ 8: missed')
    expect(html).toContain('target ≥ 10: met')
  })

  it('headlines the newest run of each, with its numbers', () => {
    expect(html).toContain('Agent names the real root cause (newest: Run 6, 2026-12-25)')
    expect(html).toContain('Anomaly detector detects (newest: Sample 7, 2026-12-23)')
    expect(html).toContain('4 <span class="text-lg font-normal text-slate-400">of 9')
    expect(html).toContain('3 of the 12 scenarios never ran; the target counts all 12.')
  })

  it('links every graded run to its CI run, so a visitor can check it', () => {
    for (const run of [...real.detector, ...real.agent].map((r) => r.run)) {
      expect(html).toContain(`href="${run.url}"`)
    }
  })

  it('puts the newest agent run first in the scenario table, heading and cells alike', () => {
    expect(html.indexOf('>Agent run 6<')).toBeLessThan(html.indexOf('>Agent run 1<'))
    const row = html.slice(html.indexOf('>C04</span>'), html.indexOf('>C05</span>')) // C04 never ran in run 6, was wrong in run 1
    expect(row.indexOf('>not run<')).toBeGreaterThan(0)
    expect(row.indexOf('>not run<')).toBeLessThan(row.indexOf('>wrong<'))
  })

  it('marks the run the quota spoiled and the scenarios that never ran', () => {
    expect(html).toContain('free daily quota ran out')
    expect(html).toContain('>not run<')
  })

  it('shows wrong answers as wrong, not only the right ones', () => {
    expect(html).toContain('wrong')
    expect(html).toContain('escalated')
    expect(html).toContain('no alert')
  })

  it('says what the agent answered when it was wrong, beside what really broke', () => {
    const c08 = real.scenarios.find((s) => s.id === 'C08')
    const answer = c08?.agent[1]
    expect(answer?.outcome).toBe('wrong') // run 2's C08 answer: a transient on the right service, the wrong category
    expect(html).toContain(`${answer?.service ?? 'x'} / ${answer?.category ?? 'x'}`)
    expect(html).toContain(`${c08?.truthService ?? 'x'} / ${c08?.truthCategory ?? 'x'}`)
  })

  it('shows the best guess of an escalation, so "escalated" does not hide a right answer', () => {
    const c05 = real.scenarios.find((s) => s.id === 'C05')
    const cell = c05?.agent[1]
    expect(cell?.outcome).toBe('escalated')
    expect(html).toContain(`best guess: ${cell?.service ?? 'x'} / ${cell?.category ?? 'x'}`)
    expect(html).toContain('named no root cause') // C11: escalated without any guess
  })

  it('has a row for each of the 12 scenarios', () => {
    for (let n = 1; n <= 12; n++) expect(html).toContain(`C${String(n).padStart(2, '0')}`)
  })

  it('is labelled as a recording with what it does not measure yet', () => {
    expect(html).toContain('Not on this page yet')
    expect(html).toContain('Recording ·')
    expect(html).toContain('the CI run that produced it')
  })

  it('says it has nothing when no run was recorded, instead of crashing', () => {
    const empty = renderToStaticMarkup(<EvalsView report={{ ...real, detector: [], agent: [], scenarios: [] }} />)
    expect(empty).toContain('No graded runs are recorded yet')
  })
})
