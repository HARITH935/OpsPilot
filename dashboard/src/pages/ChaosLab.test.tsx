import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { parseDetail } from '../lib/incidentDetail'
import { parseScenarioList } from '../lib/scenarios'
import { Run } from './ChaosLab'

const read = (path: string) => JSON.parse(readFileSync(join(__dirname, '../../public/recorded', path), 'utf8')) as Record<string, unknown>
const scenarios = parseScenarioList(read('scenarios.json')).scenarios
const incidents = (read('incidents.json').incidents as unknown[]).map(parseDetail)

// The server renderer runs no effects, so it shows the replay's first moment: one step, before the answer
describe('Run (the replay of a recorded incident)', () => {
  it('starts with the first step only, an offset from the first alarm, and no answer yet', () => {
    const scenario = scenarios.find((s) => s.id === 'C05')
    const incident = incidents.find((i) => i.id === scenario?.incidentId)
    if (!scenario || !incident) throw new Error('C05 is missing from the recording')
    const html = renderToStaticMarkup(<Run scenario={scenario} incident={incident} onAgain={() => undefined} />)
    expect(html).toContain('A recording, sped up')
    expect(html).toContain('+0:')
    expect(html).toContain(incident.timeline[0]?.summary.replace(/&/g, '&amp;') ?? 'x')
    expect(html).not.toContain(incident.timeline[incident.timeline.length - 1]?.summary ?? 'x')
    expect(html).not.toContain('The agent named')
    expect(html).toContain('Start over')
  })
})
