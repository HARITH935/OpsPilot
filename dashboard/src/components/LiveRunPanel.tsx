import { useEffect, useMemo, useRef } from 'react'
import { incidentOfRun, isGoing, runSteps, runWords } from '../lib/live'
import { useSource } from '../lib/useSource'
import type { LiveRun } from '../types/live'

const clock = (iso: string): string => new Date(iso).toISOString().slice(11, 19) + ' UTC'

const DOT = { done: 'bg-emerald-400', now: 'bg-amber-300', later: 'bg-slate-700' } as const

// What the lab is doing, step by step, for everybody who looks at the page
export function RunSteps({ run, incidentId }: { run: LiveRun; incidentId: string | null }) {
  return (
    <ol className="mt-3 grid gap-x-4 gap-y-2 text-sm sm:grid-cols-5">
      {runSteps(run, incidentId).map((step) => (
        <li key={step.words} aria-current={step.state === 'now' ? 'step' : undefined} className="flex gap-2 sm:block">
          <span aria-hidden="true" className={`mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full sm:mt-0 sm:block sm:h-1 sm:w-full ${DOT[step.state]}`} />
          <span className="sm:mt-1.5 sm:block">
            <span className={step.state === 'later' ? 'text-slate-500' : 'text-slate-100'}>{step.words}</span>
            {step.at !== null && <span className="block text-xs text-slate-400">{clock(step.at)}</span>}
          </span>
        </li>
      ))}
    </ol>
  )
}

// The run that is going, or the last one. `mine`: this visitor started it just now, so they are taken to the incident as
// soon as OpsPilot notices; everybody else gets a link.
export function LiveRunPanel({ run, mine }: { run: LiveRun; mine: boolean }) {
  // Asks again only when the run itself moved on: the lab's answer is a new object every 5 seconds
  const { id, state, faultInAt, faultOutAt } = run
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const source = useMemo(() => incidentOfRun(run), [id, state, faultInAt, faultOutAt])
  const found = useSource(source)
  const incidentId = found.status === 'ready' ? found.data : null

  useEffect(() => {
    if (mine && incidentId !== null) window.location.hash = `#/incidents/${encodeURIComponent(incidentId)}`
  }, [mine, incidentId])

  const box = useRef<HTMLElement>(null)
  useEffect(() => {
    if (mine) box.current?.scrollIntoView({ block: 'center' }) // the button they pressed can be far down the page
  }, [mine])

  return (
    <section ref={box} aria-labelledby="live-run" className="rounded-lg border border-rose-400/40 bg-slate-900 p-4">
      <h2 id="live-run" className="text-lg font-medium text-white">
        {isGoing(run) ? 'Live now: ' : 'Last live run: '}
        {run.name}
      </h2>
      <p role="status" className="mt-1 text-sm text-slate-300">
        {runWords(run, incidentId)}
        {mine && isGoing(run) && incidentId === null && ' You are taken to the incident as soon as it opens.'}
      </p>
      <RunSteps run={run} incidentId={incidentId} />
      {incidentId !== null && (
        <a
          href={`#/incidents/${encodeURIComponent(incidentId)}`}
          className="mt-3 inline-block text-sm text-sky-300 underline decoration-dotted hover:text-white"
        >
          {isGoing(run) ? 'Watch the investigation' : 'Open its incident'}
        </a>
      )}
    </section>
  )
}
