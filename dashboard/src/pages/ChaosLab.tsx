import { useEffect, useMemo, useState } from 'react'
import { Provenance } from '../components/Provenance'
import { recordedIncident, stepLabel } from '../lib/incidentDetail'
import { breakItState, nextShown, offsetLabel, publicScenarios, REPLAY_STEP_MS, replayOutcome } from '../lib/scenarios'
import { useSource, type Source } from '../lib/useSource'
import type { Viewer } from '../types/auth'
import type { IncidentDetail } from '../types/incidents'
import type { Scenario, ScenarioList } from '../types/scenarios'

// One more timeline step every REPLAY_STEP_MS: the recorded run, sped up
function useReplay(total: number): number {
  const [shown, setShown] = useState(1)
  useEffect(() => {
    if (shown >= total) return
    const handle = setTimeout(() => {
      setShown((n) => nextShown(n, total))
    }, REPLAY_STEP_MS)
    return () => {
      clearTimeout(handle)
    }
  }, [shown, total])
  return shown
}

export function Run({ scenario, incident, onAgain }: { scenario: Scenario; incident: IncidentDetail; onAgain: () => void }) {
  const total = incident.timeline.length
  const shown = useReplay(total)
  const done = shown >= total
  return (
    <div className="mt-3 rounded-lg border border-slate-800 bg-slate-950 p-4">
      <p className="text-xs text-slate-400">
        A recording, sped up: each line is a step of the real run, with the time it happened after the first alarm.
      </p>
      <ol aria-live="polite" className="mt-3 space-y-2 border-l border-slate-700 pl-4">
        {incident.timeline.slice(0, shown).map((t, i) => (
          <li key={`${t.at}-${String(i)}`} className="text-sm">
            <p className="text-xs text-slate-500">
              <span className="font-mono">{offsetLabel(incident.startedAt, t.at)}</span> · {stepLabel(t.step)}
            </p>
            <p className="text-slate-200">{t.summary}</p>
          </li>
        ))}
      </ol>
      <div className="mt-3 flex flex-wrap items-center gap-3 text-sm">
        {done ? (
          <p className="text-slate-100">
            {replayOutcome(scenario, incident.rootCause?.rootService ?? null, incident.rootCause?.category ?? null)}
          </p>
        ) : (
          <button type="button" onClick={onAgain} className="rounded border border-slate-700 px-2 py-0.5 text-xs text-slate-300 hover:text-white">
            Start over
          </button>
        )}
        {done && (
          <>
            <button type="button" onClick={onAgain} className="rounded border border-slate-700 px-2 py-0.5 text-xs text-slate-300 hover:text-white">
              Replay again
            </button>
            <a href={`#/incidents/${encodeURIComponent(incident.id)}`} className="text-xs text-slate-300 underline decoration-dotted hover:text-white">
              Open the whole incident
            </a>
          </>
        )}
      </div>
    </div>
  )
}

function Replay({ scenario, file }: { scenario: Scenario; file: string }) {
  const [round, setRound] = useState(0) // a new round remounts Run, which starts again at the first step
  const source = useMemo(() => scenario.incidentId ? recordedIncident(file, scenario.incidentId) : null, [scenario.incidentId, file])
  if (source === null) return null
  return <Loaded key={round} source={source} scenario={scenario} onAgain={() => { setRound((r) => r + 1) }} />
}

function Loaded({ source, scenario, onAgain }: { source: Source<{ incident: IncidentDetail }>; scenario: Scenario; onAgain: () => void }) {
  const state = useSource(source)
  if (state.status === 'loading') return <p className="mt-3 text-sm text-slate-400">Loading the recording…</p>
  if (state.status === 'error') return <p role="alert" className="mt-3 text-sm text-rose-200">The recording could not be loaded: {state.message}</p>
  return <Run scenario={scenario} incident={state.data.incident} onAgain={onAgain} />
}

function Card({ scenario, viewer, replayMode, open, onToggle, file }: {
  scenario: Scenario
  viewer: Viewer
  replayMode: boolean
  open: boolean
  onToggle: () => void
  file: string
}) {
  const breakIt = breakItState(viewer, replayMode)
  const replayable = scenario.incidentId !== null
  return (
    <li className="rounded-lg border border-slate-800 bg-slate-900 p-4">
      <div className="flex flex-wrap items-baseline gap-x-3">
        <span className="font-mono text-xs text-slate-500">{scenario.id}</span>
        <h2 className="text-lg font-medium text-white">{scenario.name}</h2>
      </div>
      <p className="mt-2 text-sm text-slate-300">{scenario.description}</p>
      <p className="mt-2 text-xs text-slate-400">
        Really: {scenario.truthService} / {scenario.truthCategory} · fix: {scenario.remediation.join(' or ')}
      </p>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <button
          type="button"
          disabled={!replayable}
          aria-expanded={open}
          onClick={onToggle}
          className="rounded bg-sky-500 px-3 py-1 text-sm font-medium text-slate-950 hover:bg-sky-400 disabled:cursor-not-allowed disabled:bg-slate-800 disabled:text-slate-500"
        >
          {open ? 'Hide the replay' : 'Replay it'}
        </button>
        <button type="button" disabled={!breakIt.enabled} className="rounded border border-slate-700 px-3 py-1 text-sm text-slate-500 disabled:cursor-not-allowed">
          Break it yourself
        </button>
      </div>
      <p className="mt-2 text-xs text-slate-500">
        {replayable ? breakIt.reason : 'The detector raised no alert when this was recorded, so there is nothing to replay. ' + breakIt.reason}
      </p>
      {open && replayable && <Replay scenario={scenario} file={file} />}
    </li>
  )
}

export function ChaosLab({ source, viewer, replayMode, incidentsFile }: {
  source: Source<ScenarioList>
  viewer: Viewer
  replayMode: boolean
  incidentsFile: string
}) {
  const state = useSource(source)
  const [openId, setOpenId] = useState<string | null>(null)
  return (
    <div>
      <h1 className="text-2xl font-semibold text-white">Chaos Lab</h1>
      <p className="mt-2 max-w-2xl text-slate-400">
        Safe failures the shop can be put through, one card each. Replay a recorded run to watch OpsPilot detect, investigate and
        conclude, step by step, and see whether its answer matched what really broke.
      </p>
      <div className="mt-6 space-y-6">
        {state.status === 'loading' && <p className="text-slate-400">Loading…</p>}
        {state.status === 'error' && (
          <p role="alert" className="rounded-lg border border-rose-400/30 bg-rose-400/10 px-4 py-3 text-rose-200" title={state.message}>
            The scenarios could not be loaded.
          </p>
        )}
        {state.status === 'ready' && (
          <>
            <Provenance provenance={state.data.provenance} />
            <ul className="grid gap-4 lg:grid-cols-2">
              {publicScenarios(state.data).map((scenario) => (
                <Card
                  key={scenario.id}
                  scenario={scenario}
                  viewer={viewer}
                  replayMode={replayMode}
                  open={openId === scenario.id}
                  onToggle={() => { setOpenId(openId === scenario.id ? null : scenario.id) }}
                  file={incidentsFile}
                />
              ))}
            </ul>
            <p className="text-xs text-slate-500">
              Only the scenarios marked public in the repository are listed; the others stay in the CI benchmark.
            </p>
          </>
        )}
      </div>
    </div>
  )
}
