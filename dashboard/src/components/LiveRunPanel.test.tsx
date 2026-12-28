import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import type { LiveRun } from '../types/live'
import { LiveRunPanel, RunSteps } from './LiveRunPanel'

const run = (over: Partial<LiveRun> = {}): LiveRun => ({
  id: 'c05-1',
  scenario: 'C05',
  name: 'Bad deploy',
  state: 'broken',
  startedAt: '2026-12-28T10:00:00Z',
  faultInAt: '2026-12-28T10:00:20Z',
  faultOutAt: null,
  repaired: false,
  problem: null,
  ...over,
})

describe('LiveRunPanel: a run, for everybody who looks', () => {
  it('names the fault, and tells only the person who started it that they will be taken along', () => {
    expect(renderToStaticMarkup(<LiveRunPanel run={run()} mine={false} />)).toContain('Live now: Bad deploy')
    expect(renderToStaticMarkup(<LiveRunPanel run={run()} mine={false} />)).not.toContain('You are taken to the incident')
    expect(renderToStaticMarkup(<LiveRunPanel run={run()} mine />)).toContain('You are taken to the incident')
  })
  it('does not call a run that is over live', () => {
    const html = renderToStaticMarkup(<LiveRunPanel run={run({ state: 'done', faultOutAt: '2026-12-28T10:07:00Z', repaired: true })} mine />)
    expect(html).toContain('Last live run: Bad deploy')
    expect(html).toContain('the approved fix repaired the shop')
    expect(html).not.toContain('You are taken')
  })
})

describe('RunSteps', () => {
  it('shows the times it knows, in UTC, and marks the step that is going for a screen reader', () => {
    const html = renderToStaticMarkup(<RunSteps run={run()} incidentId={null} />)
    expect(html).toContain('10:00:20 UTC')
    expect(html.match(/aria-current="step"/g)).toHaveLength(1)
    expect(html).toMatch(/aria-current="step"[^>]*>.*?OpsPilot notices/)
  })
  it('has no step going once the run is over', () => {
    expect(renderToStaticMarkup(<RunSteps run={run({ state: 'failed', faultInAt: null })} incidentId={null} />)).not.toContain('aria-current')
  })
})
