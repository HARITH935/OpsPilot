import { existsSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { parseDetail } from '../lib/incidentDetail'
import { noLab } from '../lib/live'
import { parseScenarioList } from '../lib/scenarios'
import { Card, ChaosLab, PROOF_URL, Run } from './ChaosLab'

const read = (path: string) => JSON.parse(readFileSync(join(__dirname, '../../public/recorded', path), 'utf8')) as Record<string, unknown>
const scenarios = parseScenarioList(read('scenarios.json')).scenarios
const incidents = (read('incidents.json').incidents as unknown[]).map(parseDetail)

const scenario = (id: string) => {
  const found = scenarios.find((s) => s.id === id)
  if (!found) throw new Error(`${id} is missing from the recording`)
  return found
}

describe('"Break it yourself" stands only where something can be broken', () => {
  const button = { enabled: false, reason: 'Log in first.', sending: false, refusal: null, onBreak: () => undefined }
  const card = (id: string, breakIt: typeof button | null) =>
    renderToStaticMarkup(<Card scenario={scenario(id)} breakIt={breakIt} open={false} onToggle={() => undefined} file="x" />)
  const page = (replayMode: boolean) =>
    renderToStaticMarkup(
      <ChaosLab source={{ load: () => Promise.reject(new Error('x')) }} viewer={{ status: 'anonymous' }} replayMode={replayMode} lab={noLab} incidentsFile="x" />,
    )

  it('a card on the public page has the replay and no second button', () => {
    expect(card('C05', null)).toContain('Replay it')
    expect(card('C05', null)).not.toContain('Break it yourself')
  })
  it('a card in the live lab has both, and says why the button is off', () => {
    expect(card('C05', button)).toContain('Break it yourself')
    expect(card('C05', button)).toContain('Log in first.')
  })
  it('a card without a recording says so on either page', () => {
    for (const html of [card('C08', null), card('C08', button)]) expect(html).toContain('there is nothing to replay')
  })
  it('the public page says once where the real shop is broken, and links to what happened there', () => {
    expect(page(true)).toContain('only works on the test cluster')
    expect(page(true)).toContain(`href="${PROOF_URL}"`)
    expect(page(false)).not.toContain(PROOF_URL)
    expect(page(false)).toContain('break the test shop yourself')
  })
  it('the link leads to a chapter that exists', () => {
    const [file, chapter] = PROOF_URL.split('/blob/main/')[1]?.split('#') ?? []
    const path = join(__dirname, '../../..', file ?? '?')
    expect(existsSync(path)).toBe(true)
    expect(chapter).toBe('the-proof') // GitHub's name for the heading below
    expect(readFileSync(path, 'utf8')).toContain('\n## The proof\n')
  })
})

// The server renderer runs no effects, so it shows the replay's first moment: one step, before the answer
describe('Run (the replay of a recorded incident)', () => {
  it('starts with the first step only, an offset from the first alarm, and no answer yet', () => {
    const incident = incidents.find((i) => i.id === scenario('C05').incidentId)
    if (!incident) throw new Error('C05 is missing from the recording')
    const html = renderToStaticMarkup(<Run scenario={scenario('C05')} incident={incident} onAgain={() => undefined} />)
    expect(html).toContain('A recording, sped up')
    expect(html).toContain('+0:')
    expect(html).toContain(incident.timeline[0]?.summary.replace(/&/g, '&amp;') ?? 'x')
    expect(html).not.toContain(incident.timeline[incident.timeline.length - 1]?.summary ?? 'x')
    expect(html).not.toContain('The agent named')
    expect(html).toContain('Start over')
  })
})
