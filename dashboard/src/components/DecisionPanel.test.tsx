import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
import type { DecisionMode } from '../lib/decision'
import { DecisionPanel, noteFor, type PanelProps } from './DecisionPanel'

const html = (mode: DecisionMode, over: Partial<PanelProps> = {}) =>
  renderToStaticMarkup(<DecisionPanel mode={mode} busy={null} result={null} onDecide={vi.fn()} {...over} />)

// React writes a switched-off button as `disabled=""`
const disabledButtons = (markup: string) => (markup.match(/<button[^>]*disabled=""/g) ?? []).length

const OFF_MODES: DecisionMode[] = [
  { kind: 'no-plan' },
  { kind: 'recording' },
  { kind: 'loading' },
  { kind: 'unreadable', message: 'boom' },
  { kind: 'no-answer-needed' },
  { kind: 'decided', approval: 'approved' },
  { kind: 'decided', approval: 'rejected' },
  { kind: 'locked', reason: 'checking' },
  { kind: 'locked', reason: 'unknown' },
  { kind: 'locked', reason: 'login' },
  { kind: 'locked', reason: 'not-admin' },
  { kind: 'plan-moved' },
]

describe('DecisionPanel', () => {
  it('has both buttons switched on only when the answer is ready', () => {
    const markup = html({ kind: 'ready', planId: 'abc' })
    expect(markup).toContain('Approve')
    expect(markup).toContain('Reject')
    expect(disabledButtons(markup)).toBe(0)
  })

  it.each(OFF_MODES.map((m) => [JSON.stringify(m), m] as const))('has both buttons off, with a reason, for %s', (_name, mode) => {
    const markup = html(mode)
    expect(disabledButtons(markup)).toBe(2)
    expect(noteFor(mode).length).toBeGreaterThan(10)
    expect(markup).toContain(noteFor(mode).replace(/&/g, '&amp;').replace(/'/g, '&#x27;'))
  })

  it('switches both buttons off while an answer is on its way, and says which one', () => {
    const markup = html({ kind: 'ready', planId: 'abc' }, { busy: 'approve' })
    expect(disabledButtons(markup)).toBe(2)
    expect(markup).toContain('Approving…')
    expect(html({ kind: 'ready', planId: 'abc' }, { busy: 'reject' })).toContain('Rejecting…')
  })

  it('says what a refused answer got, as an alert, and a success as a status', () => {
    const refused = html({ kind: 'ready', planId: 'abc' }, { result: { ok: false, text: 'Refused (403)' } })
    expect(refused).toContain('role="alert"')
    expect(refused).toContain('Refused (403)')
    const done = html({ kind: 'decided', approval: 'approved' }, { result: { ok: true, text: 'Approved.' } })
    expect(done).toContain('role="status"')
  })

  it('tells a viewer who may not approve why, in words', () => {
    expect(noteFor({ kind: 'locked', reason: 'not-admin' })).toMatch(/only an admin/)
    expect(noteFor({ kind: 'locked', reason: 'login' })).toMatch(/logging in/)
    expect(noteFor({ kind: 'recording' })).toMatch(/recording/)
  })
})
