import { Provenance } from '../components/Provenance'
import { SeverityBadge, StatusText } from '../components/IncidentBadges'
import { formatDuration, formatTime } from '../lib/incidents'
import type { IncidentSource } from '../lib/incidents'
import { useSource } from '../lib/useSource'
import type { IncidentSummary } from '../types/incidents'

// What the recording knows and a live incident does not: which scenario was injected, what really broke, and how the
// grader scored the agent's answer. Shown beside the agent's answer, never instead of it.
function Recorded({ incident }: { incident: IncidentSummary }) {
  const truth = incident.recorded
  if (!truth) return null
  if (truth.scenario === null) {
    return <p className="mt-1 text-xs text-slate-500">No scenario was running: a false alarm.</p>
  }
  const said = truth.agentService ? `${truth.agentService} / ${truth.agentCategory ?? '?'}` : 'no root cause (escalated)'
  return (
    <p className="mt-1 text-xs text-slate-500">
      Scenario {truth.scenario} {truth.scenarioName}: really {truth.truthService} / {truth.truthCategory}. Agent said {said}.
      {truth.graded && truth.outcome && <span className="text-slate-300"> Graded: {truth.outcome}.</span>}
      {truth.run?.kind === 'remediation' && <span className="text-slate-400"> · remediation run</span>}
    </p>
  )
}

export function Incidents({ source }: { source: IncidentSource }) {
  const state = useSource(source)

  return (
    <div>
      <h1 className="text-2xl font-semibold text-white">Incidents</h1>
      <p className="mt-2 max-w-2xl text-slate-400">
        Every incident the agent has looked at, newest first: how severe, where it stands, and what the agent concluded.
      </p>
      <div className="mt-6 space-y-6">
        {state.status === 'loading' && <p className="text-slate-400">Loading…</p>}
        {state.status === 'error' && (
          <p role="alert" className="rounded-lg border border-rose-400/30 bg-rose-400/10 px-4 py-3 text-rose-200" title={state.message}>
            The incidents could not be loaded.
          </p>
        )}
        {state.status === 'ready' && (
          <>
            <Provenance provenance={state.data.provenance} />
            {state.data.incidents.length === 0 ? (
              <p className="text-slate-400">No incidents yet: nothing has alarmed.</p>
            ) : (
              <ul className="divide-y divide-slate-800 rounded-lg border border-slate-800 bg-slate-900">
                {state.data.incidents.map((incident) => (
                  <li key={incident.id}>
                    <a href={`#/incidents/${encodeURIComponent(incident.id)}`} className="block px-4 py-3 hover:bg-slate-800/60">
                      <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
                        <SeverityBadge severity={incident.severity} />
                        <span className="font-medium text-white">{incident.service}</span>
                        {incident.services.length > 1 && (
                          <span className="text-xs text-slate-400">+ {incident.services.filter((s) => s !== incident.service).join(', ')}</span>
                        )}
                        <span className="text-sm">
                          <StatusText status={incident.status} />
                        </span>
                        <span className="ml-auto text-xs text-slate-400">
                          {formatTime(incident.startedAt)} · time to recover: {formatDuration(incident.mttrSeconds)}
                        </span>
                      </div>
                      <p className="mt-1 line-clamp-2 text-sm text-slate-300">
                        {incident.rootCauseSummary ?? 'No root cause named yet.'}
                      </p>
                      <Recorded incident={incident} />
                    </a>
                  </li>
                ))}
              </ul>
            )}
            {state.data.hasMore && <p className="text-sm text-slate-400">Showing the newest 50; older incidents are not listed here.</p>}
          </>
        )}
      </div>
    </div>
  )
}
